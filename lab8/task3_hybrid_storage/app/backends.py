"""Хранилища HOT/WARM: локальный каталог и FUSE-точка MinIO."""
import os
import re
from pathlib import Path


def validate_name(name):
    # Не разрешаем абсолютные пути, подкаталоги и '..'.
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", name):
        raise ValueError("Use a plain filename: letters, digits, dot, _ or -")
    return name


class DirectoryStorage:
    def __init__(self, root, require_mount=False):
        self.root = Path(root).resolve()
        self.require_mount = require_mount
        self.check_ready()

    def check_ready(self):
        if not self.root.is_dir():
            raise RuntimeError(f"Missing storage directory: {self.root}")
        if self.require_mount and not os.path.ismount(self.root):
            raise RuntimeError(f"WARM is not mounted: {self.root}")

    def _path(self, name):
        self.check_ready()
        path = self.root / validate_name(name)
        if path.is_symlink():
            raise RuntimeError("Symbolic links are not accepted")
        return path

    def exists(self, name):
        return self._path(name).is_file()

    def read(self, name):
        return self._path(name).read_bytes()

    def write(self, name, data):
        path = self._path(name)
        # xb создаёт только новый файл. Существующий файл не перезаписывается.
        created = False
        try:
            with path.open("xb") as file:
                created = True
                file.write(data)
        except Exception:
            if created:
                # При неудачной записи убирается только созданная нами копия.
                path.unlink(missing_ok=True)
            raise

    def delete(self, name):
        self._path(name).unlink(missing_ok=True)
