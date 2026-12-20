"""Доступ к MinIO через смонтированные файловые системы."""
import os
from pathlib import Path
from .base import BenchmarkBase


class FilesystemBenchmark(BenchmarkBase):
    def __init__(self, name, mountpoint, require_mount=True):
        super().__init__(name)
        self.root = Path(mountpoint).resolve()
        self.require_mount = require_mount
        self.check_ready()

    def check_ready(self):
        if not self.root.is_dir():
            raise RuntimeError(f"Directory does not exist: {self.root}")
        if self.require_mount and not os.path.ismount(self.root):
            raise RuntimeError(f"Not a mountpoint: {self.root}")

    def path(self, key):
        # Наш бенчмарк использует только плоские, уникальные имена.
        # Запрещаем выход из выделенной директории.
        if not key or key in (".", "..") or "/" in key or "\\" in key:
            raise ValueError(f"Invalid object key: {key}")
        return self.root / key

    def put(self, key, data):
        # open/write/close: goofys отправляет данные при закрытии файла.
        with self.path(key).open("wb") as file:
            file.write(data)

    def get(self, key):
        return self.path(key).read_bytes()

    def read_range(self, key, offset, length):
        with self.path(key).open("rb") as file:
            file.seek(offset)
            return file.read(length)
