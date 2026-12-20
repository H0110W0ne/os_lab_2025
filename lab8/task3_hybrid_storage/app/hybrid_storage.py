"""Менеджер трёхуровневого хранилища: метаданные, миграция и восстановление."""
import hashlib
import json
import math
import os
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, replace
from enum import Enum
from pathlib import Path

from .backends import validate_name

DAY = 24 * 60 * 60


class StorageTier(str, Enum):
    HOT = "HOT"
    WARM = "WARM"
    COLD = "COLD"


@dataclass(frozen=True)
class FileMetadata:
    filename: str
    tier: StorageTier
    size: int
    created_at: float
    last_accessed: float
    access_count: int
    checksum: str


def checksum(data):
    # SHA-256 позволяет проверить, что байты файла сохранились после копирования.
    return hashlib.sha256(data).hexdigest()


class MetadataStore:
    """Каталог файлов и журнал сохраняются в отдельном Docker-томе."""
    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / "metadata.json"
        self.log_path = self.directory / "events.jsonl"
        if not self.directory.is_dir():
            raise RuntimeError(f"Metadata directory does not exist: {directory}")

    def load(self):
        if not self.path.exists():
            return {}
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        result = {}
        for name, values in raw.items():
            validate_name(name)
            values["tier"] = StorageTier(values["tier"])
            meta = FileMetadata(**values)
            if meta.filename != name:
                raise ValueError("Metadata filename mismatch")
            result[name] = meta
        return result

    def save(self, metadata):
        # Записываем новый JSON во временный файл, затем заменяем старый
        # целиком. Прерванная запись не должна испортить прежний каталог.
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                    dir=self.directory, prefix="metadata-", suffix=".tmp",
                    delete=False) as file:
                temporary = Path(file.name)
                json.dump({name: asdict(meta) for name, meta in metadata.items()},
                          file, indent=2, ensure_ascii=False)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()

    def event(self, event):
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(event, ensure_ascii=False) + "\n")

    def recent_events(self, limit=20):
        if not self.log_path.exists():
            return []
        return [json.loads(line) for line in
                self.log_path.read_text(encoding="utf-8").splitlines()[-limit:]]


class HybridStorageManager:
    def __init__(self, storages, metadata_store, hot_days=7, warm_days=30,
                 cold_delay=2, clock=time.time, sleep=time.sleep):
        if set(storages) != set(StorageTier):
            raise ValueError("HOT, WARM and COLD backends are required")
        if not (0 < hot_days < warm_days) or cold_delay < 0:
            raise ValueError("Expected 0 < hot_days < warm_days and cold_delay >= 0")
        self.storages = storages
        self.store = metadata_store
        self.metadata = metadata_store.load()
        self.hot_seconds = hot_days * DAY
        self.warm_seconds = warm_days * DAY
        self.cold_delay = cold_delay
        self.clock, self.sleep = clock, sleep
        # RLock защищает метаданные от одновременной работы CLI и фонового потока.
        self.lock = threading.RLock()

    def _event(self, action, name, **details):
        event = {"time": self.clock(), "action": action, "filename": name, **details}
        try:
            self.store.event(event)
        except OSError as exc:
            # Отказ журнала не должен отменять уже сохранённую миграцию.
            print(f"WARNING: event log unavailable: {exc}", flush=True)

    def _commit(self, meta):
        # Сначала сохраняем новый каталог; только после успеха меняем память.
        updated = dict(self.metadata)
        updated[meta.filename] = meta
        self.store.save(updated)
        self.metadata = updated

    def _find(self, name):
        validate_name(name)
        if name not in self.metadata:
            raise FileNotFoundError(name)
        return self.metadata[name]

    @staticmethod
    def _validate_data(meta, data):
        if len(data) != meta.size or checksum(data) != meta.checksum:
            raise IOError(f"Checksum/size mismatch: {meta.filename}")

    def put(self, filename, data):
        validate_name(filename)
        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")
        with self.lock:
            if filename in self.metadata or self.storages[StorageTier.HOT].exists(filename):
                raise FileExistsError(filename)
            now = self.clock()
            meta = FileMetadata(filename, StorageTier.HOT, len(data), now, now, 1,
                                checksum(data))
            hot = self.storages[StorageTier.HOT]
            hot.write(filename, data)
            self._validate_data(meta, hot.read(filename))
            self._commit(meta)
            self._event("PUT", filename, target="HOT", size=meta.size)
            return meta

    def _move(self, meta, target):
        """Копирование -> проверка -> фиксация метаданных -> удаление исходной копии."""
        source = self.storages[meta.tier]
        destination = self.storages[target]
        data = source.read(meta.filename)
        self._validate_data(meta, data)

        # После прерванной миграции могла остаться копия назначения.
        # Не перезаписываем её: переиспользуем только полностью совпавшие данные.
        if not destination.exists(meta.filename):
            destination.write(meta.filename, data)
        self._validate_data(meta, destination.read(meta.filename))

        # Если сохранение каталога не удалось, исходный файл остаётся на месте.
        updated = replace(meta, tier=target)
        self._commit(updated)
        try:
            source.delete(meta.filename)
        except Exception as exc:
            # Каталог уже указывает на проверенную копию. Старая копия
            # сохраняется, чтобы сбой удаления не привёл к потере данных.
            self._event("CLEANUP_WARNING", meta.filename, error=str(exc))
        self._event("MOVE", meta.filename, source=meta.tier.value,
                    target=target.value, size=meta.size)
        return data

    def get(self, filename):
        with self.lock:
            meta = self._find(filename)
            if meta.tier != StorageTier.HOT:
                if meta.tier == StorageTier.COLD:
                    self._event("RESTORE", filename, simulated_seconds=self.cold_delay)
                    self.sleep(self.cold_delay)  # только имитация задержки архива
                data = self._move(meta, StorageTier.HOT)
                meta = self._find(filename)
            else:
                data = self.storages[StorageTier.HOT].read(filename)
                self._validate_data(meta, data)
            self._commit(replace(meta, last_accessed=self.clock(),
                                 access_count=meta.access_count + 1))
            self._event("GET", filename, tier="HOT")
            return data

    def migrate(self):
        """Автоматическая политика: одна ступень за один проход."""
        messages = []
        with self.lock:
            now = self.clock()
            for meta in list(self.metadata.values()):
                age = now - meta.last_accessed
                target = None
                if meta.tier == StorageTier.HOT and age > self.hot_seconds:
                    target = StorageTier.WARM
                elif meta.tier == StorageTier.WARM and age > self.warm_seconds:
                    target = StorageTier.COLD
                if target is None:
                    continue
                try:
                    self._move(meta, target)
                    messages.append(f"{meta.filename}: {meta.tier.value} -> {target.value}")
                except Exception as exc:
                    self._event("MIGRATION_ERROR", meta.filename,
                                source=meta.tier.value, target=target.value, error=str(exc))
                    messages.append(f"ERROR {meta.filename}: {exc}")
        return messages

    def mark_age_for_demo(self, filename, days):
        """Меняем только метаданные учебного файла, не часы ОС."""
        if not math.isfinite(days) or days < 0 or days > 3650:
            raise ValueError("Demo age must be between 0 and 3650 days")
        with self.lock:
            meta = self._find(filename)
            self._commit(replace(meta, last_accessed=self.clock() - days * DAY))
            self._event("DEMO_AGE", filename, days=days)

    def status(self):
        with self.lock:
            return sorted(self.metadata.values(), key=lambda meta: meta.filename)

    def physical_locations(self):
        with self.lock:
            return {name: {tier.value: self.storages[tier].exists(name)
                           for tier in StorageTier} for name in sorted(self.metadata)}


class PeriodicMigrator:
    """Фоновый поток проверяет политику без ручной команды migrate."""
    def __init__(self, manager, interval=5, notify=print):
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError("Migration interval must be positive")
        self.manager, self.interval, self.notify = manager, interval, notify
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self.stop_event.wait(self.interval):
            try:
                for message in self.manager.migrate():
                    self.notify("[AUTO] " + message)
            except Exception as exc:
                self.notify(f"[AUTO ERROR] {exc}")

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join()
