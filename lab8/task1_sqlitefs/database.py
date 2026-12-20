"""SQLite: метаданные и содержимое файлов хранятся в двух таблицах."""

import sqlite3
import threading
from contextlib import contextmanager


class Database:
    def __init__(self, db_path):
        # Один объект соединения; блокировка не даёт потокам смешивать транзакции.
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")

        with self.transaction() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT UNIQUE NOT NULL,
                    mode INTEGER NOT NULL,
                    uid INTEGER NOT NULL,
                    gid INTEGER NOT NULL,
                    size INTEGER NOT NULL DEFAULT 0,
                    atime REAL NOT NULL,
                    mtime REAL NOT NULL,
                    ctime REAL NOT NULL,
                    nlink INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS file_data (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_id INTEGER NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    data BLOB NOT NULL,
                    FOREIGN KEY (file_id) REFERENCES files(id) ON DELETE CASCADE,
                    UNIQUE (file_id, chunk_index)
                );
                CREATE INDEX IF NOT EXISTS idx_files_path ON files(path);
                CREATE INDEX IF NOT EXISTS idx_file_data_file_id
                    ON file_data(file_id);
            """)

    @contextmanager
    def transaction(self):
        # При успехе SQLite сохраняет изменения (commit),
        # при исключении отменяет их (rollback).
        with self.lock, self.conn:
            yield self.conn

    def close(self):
        with self.lock:
            self.conn.close()
