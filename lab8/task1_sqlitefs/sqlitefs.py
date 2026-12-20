"""Учебная FUSE-файловая система с хранением данных в SQLite."""

import argparse
import errno
import os
import posixpath
import stat
import time
from pathlib import Path

from database import Database

CHUNK_SIZE = 4096


def _error(code):
    # fusepy преобразует OSError с номером errno в ошибку файловой операции Linux.
    raise OSError(code, os.strerror(code))


class SQLiteFS:
    """Операции ФС. Они не зависят от монтирования: их можно тестировать отдельно."""

    def __init__(self, database, owner=None):
        self.db = database
        # В Linux берём UID/GID пользователя, который запустил программу.
        # Значения по умолчанию нужны для запуска модульных тестов на Windows.
        self.owner = owner or (
            lambda: (getattr(os, "getuid", lambda: 0)(),
                     getattr(os, "getgid", lambda: 0)())
        )
        with self.db.transaction() as conn:
            if self._find(conn, "/") is None:
                self._insert(conn, "/", stat.S_IFDIR | 0o755, 2)

    @staticmethod
    def _find(conn, path):
        return conn.execute("SELECT * FROM files WHERE path = ?", (path,)).fetchone()

    def _need(self, conn, path):
        row = self._find(conn, path)
        if row is None:
            _error(errno.ENOENT)
        return row

    def _directory(self, conn, path):
        row = self._need(conn, path)
        if not stat.S_ISDIR(row["mode"]):
            _error(errno.ENOTDIR)
        return row

    def _file(self, conn, path):
        row = self._need(conn, path)
        if not stat.S_ISREG(row["mode"]):
            _error(errno.EISDIR)
        return row

    def _insert(self, conn, path, mode, nlink):
        uid, gid = self.owner()
        now = time.time()
        conn.execute(
            """INSERT INTO files(path, mode, uid, gid, atime, mtime, ctime, nlink)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (path, mode, uid, gid, now, now, now, nlink),
        )

    @staticmethod
    def _touch_parent(conn, path, link_delta=0):
        # Создание, удаление или переименование объекта меняет его родителя.
        parent = posixpath.dirname(path) or "/"
        now = time.time()
        conn.execute(
            "UPDATE files SET mtime=?, ctime=?, nlink=nlink+? WHERE path=?",
            (now, now, link_delta, parent),
        )

    @staticmethod
    def _descendants(conn, path):
        # substr вместо LIKE: имена с '%' и '_' тоже работают правильно.
        prefix = path.rstrip("/") + "/"
        return conn.execute(
            "SELECT id, path FROM files WHERE substr(path,1,?)=? AND path<>?",
            (len(prefix), prefix, path),
        ).fetchall()

    def getattr(self, path, fh=None):
        with self.db.transaction() as conn:
            row = self._need(conn, path)
            # Linux ожидает атрибуты с именами st_*.
            return {f"st_{name}": row[name] for name in
                    ("mode", "uid", "gid", "size", "atime", "mtime", "ctime", "nlink")}

    def readdir(self, path, fh=None):
        with self.db.transaction() as conn:
            self._directory(conn, path)
            names = [posixpath.basename(row["path"])
                     for row in self._descendants(conn, path)
                     if posixpath.dirname(row["path"]) == path]
            return [".", ".."] + sorted(names)

    def create(self, path, mode, fi=None):
        with self.db.transaction() as conn:
            self._directory(conn, posixpath.dirname(path) or "/")
            if self._find(conn, path) is not None:
                _error(errno.EEXIST)
            # S_IFREG обозначает обычный файл, младшие биты — его права.
            self._insert(conn, path, stat.S_IFREG | (mode & 0o7777), 1)
            self._touch_parent(conn, path)
        return 0

    def open(self, path, flags):
        with self.db.transaction() as conn:
            self._file(conn, path)
        return 0

    def mkdir(self, path, mode):
        with self.db.transaction() as conn:
            self._directory(conn, posixpath.dirname(path) or "/")
            if self._find(conn, path) is not None:
                _error(errno.EEXIST)
            self._insert(conn, path, stat.S_IFDIR | (mode & 0o7777), 2)
            self._touch_parent(conn, path, 1)
        return 0

    def unlink(self, path):
        with self.db.transaction() as conn:
            row = self._file(conn, path)
            # ON DELETE CASCADE удалит только чанки данного файла.
            conn.execute("DELETE FROM files WHERE id=?", (row["id"],))
            self._touch_parent(conn, path)
        return 0

    def rmdir(self, path):
        if path == "/":
            _error(errno.EBUSY)
        with self.db.transaction() as conn:
            row = self._directory(conn, path)
            if self._descendants(conn, path):
                _error(errno.ENOTEMPTY)
            conn.execute("DELETE FROM files WHERE id=?", (row["id"],))
            self._touch_parent(conn, path, -1)
        return 0

    @staticmethod
    def _chunk(conn, file_id, index):
        row = conn.execute(
            "SELECT data FROM file_data WHERE file_id=? AND chunk_index=?",
            (file_id, index),
        ).fetchone()
        # Незанятый чанк разреженного файла читается как последовательность нулей.
        return bytes(row["data"]).ljust(CHUNK_SIZE, b"\0") if row else bytes(CHUNK_SIZE)

    @staticmethod
    def _save_chunk(conn, file_id, index, data):
        conn.execute(
            """INSERT INTO file_data(file_id, chunk_index, data) VALUES (?, ?, ?)
               ON CONFLICT(file_id, chunk_index) DO UPDATE SET data=excluded.data""",
            (file_id, index, bytes(data)),
        )

    def read(self, path, size, offset, fh=None):
        if size < 0 or offset < 0:
            _error(errno.EINVAL)
        with self.db.transaction() as conn:
            row = self._file(conn, path)
            end = min(offset + size, row["size"])
            result = bytearray()
            # Читаем только блоки, пересекающиеся с запрошенным диапазоном.
            while offset < end:
                index, inside = divmod(offset, CHUNK_SIZE)
                count = min(end - offset, CHUNK_SIZE - inside)
                chunk = self._chunk(conn, row["id"], index)
                result.extend(chunk[inside:inside + count])
                offset += count
            conn.execute("UPDATE files SET atime=? WHERE id=?", (time.time(), row["id"]))
            return bytes(result)

    def write(self, path, data, offset, fh=None):
        if offset < 0:
            _error(errno.EINVAL)
        with self.db.transaction() as conn:
            row = self._file(conn, path)
            written = 0
            # Смещение может указывать в середину чанка или даже за концом файла.
            while written < len(data):
                index, inside = divmod(offset + written, CHUNK_SIZE)
                count = min(len(data) - written, CHUNK_SIZE - inside)
                chunk = bytearray(self._chunk(conn, row["id"], index))
                # Сохраняем остальные байты блока, заменяя только нужный участок.
                chunk[inside:inside + count] = data[written:written + count]
                self._save_chunk(conn, row["id"], index, chunk)
                written += count
            if written:
                now = time.time()
                size = max(row["size"], offset + written)
                conn.execute("UPDATE files SET size=?,mtime=?,ctime=? WHERE id=?",
                             (size, now, now, row["id"]))
        return written

    def truncate(self, path, length, fh=None):
        if length < 0:
            _error(errno.EINVAL)
        with self.db.transaction() as conn:
            row = self._file(conn, path)
            if length < row["size"]:
                index, inside = divmod(length, CHUNK_SIZE)
                # Нулевой остаток означает, что этот чанк тоже нужно удалить.
                first_unused = index + bool(inside)
                conn.execute(
                    "DELETE FROM file_data WHERE file_id=? AND chunk_index>=?",
                    (row["id"], first_unused),
                )
                if inside:
                    # Обнуляем хвост: при последующем расширении старые байты
                    # не должны появляться снова.
                    chunk = self._chunk(conn, row["id"], index)
                    self._save_chunk(conn, row["id"], index,
                                     chunk[:inside] + bytes(CHUNK_SIZE - inside))
            now = time.time()
            # При расширении недостающие чанки будут читаться как нули.
            conn.execute("UPDATE files SET size=?,mtime=?,ctime=? WHERE id=?",
                         (length, now, now, row["id"]))
        return 0

    def chmod(self, path, mode):
        with self.db.transaction() as conn:
            row = self._need(conn, path)
            # Меняем права, не меняя тип объекта (файл или директория).
            new_mode = stat.S_IFMT(row["mode"]) | (mode & 0o7777)
            conn.execute("UPDATE files SET mode=?,ctime=? WHERE id=?",
                         (new_mode, time.time(), row["id"]))
        return 0

    def chown(self, path, uid, gid):
        with self.db.transaction() as conn:
            row = self._need(conn, path)
            # -1 (или его беззнаковое представление) означает «не менять».
            uid = row["uid"] if uid in (-1, 0xFFFFFFFF) else uid
            gid = row["gid"] if gid in (-1, 0xFFFFFFFF) else gid
            conn.execute("UPDATE files SET uid=?,gid=?,ctime=? WHERE id=?",
                         (uid, gid, time.time(), row["id"]))
        return 0

    def utimens(self, path, times=None):
        with self.db.transaction() as conn:
            row = self._need(conn, path)
            now = time.time()
            atime, mtime = times if times is not None else (now, now)
            conn.execute("UPDATE files SET atime=?,mtime=?,ctime=? WHERE id=?",
                         (atime, mtime, now, row["id"]))
        return 0

    def rename(self, old, new):
        if old == "/" or new == "/":
            _error(errno.EBUSY)
        with self.db.transaction() as conn:
            source = self._need(conn, old)
            if old == new:
                return 0
            is_dir = stat.S_ISDIR(source["mode"])
            if is_dir and new.startswith(old + "/"):
                _error(errno.EINVAL)
            self._directory(conn, posixpath.dirname(new) or "/")
            target = self._find(conn, new)
            if target is not None:
                target_dir = stat.S_ISDIR(target["mode"])
                if is_dir != target_dir:
                    _error(errno.ENOTDIR if is_dir else errno.EISDIR)
                if target_dir and self._descendants(conn, new):
                    _error(errno.ENOTEMPTY)
                conn.execute("DELETE FROM files WHERE id=?", (target["id"],))
                if target_dir:
                    self._touch_parent(conn, new, -1)
            descendants = self._descendants(conn, old) if is_dir else []
            conn.execute("UPDATE files SET path=?,ctime=? WHERE id=?",
                         (new, time.time(), source["id"]))
            # Идентификаторы файлов не меняются, поэтому чанки остаются на месте.
            for row in descendants:
                new_path = new + row["path"][len(old):]
                conn.execute("UPDATE files SET path=? WHERE id=?", (new_path, row["id"]))
            self._touch_parent(conn, old, -int(is_dir))
            self._touch_parent(conn, new, int(is_dir))
        return 0

    # Данные фиксируются в SQLite после каждой операции записи.
    def flush(self, path, fh=None):
        return 0

    def release(self, path, fh=None):
        return 0

    def fsync(self, path, datasync, fh=None):
        return 0


def main():
    # Импорт нужен только при реальном монтировании в Linux.
    from fuse import FUSE, Operations, fuse_get_context

    parser = argparse.ArgumentParser(description="SQLite FUSE filesystem")
    parser.add_argument("mountpoint", help="Existing empty mount directory")
    parser.add_argument("--database", default="test.db")
    parser.add_argument("--foreground", action="store_true")
    args = parser.parse_args()

    mount = Path(args.mountpoint).resolve()
    db_path = Path(args.database).resolve()
    if not mount.is_dir() or os.path.ismount(mount) or any(mount.iterdir()):
        parser.error("Mount point must be an existing empty, unmounted directory")
    if db_path == mount or mount in db_path.parents:
        parser.error("Database must be outside the mount directory")

    # SQLiteFS реализует операции, а Operations предоставляет остальные
    # стандартные callback-функции FUSE.
    class MountedSQLiteFS(SQLiteFS, Operations):
        pass

    db = Database(db_path)
    # Корень создаётся ещё до монтирования от имени текущего пользователя.
    fs = MountedSQLiteFS(db)
    # После монтирования UID/GID берём из контекста файлового запроса.
    fs.owner = lambda: fuse_get_context()[:2]
    try:
        FUSE(fs, str(mount), foreground=args.foreground, nothreads=True,
             default_permissions=True)
    finally:
        db.close()


if __name__ == "__main__":
    main()
