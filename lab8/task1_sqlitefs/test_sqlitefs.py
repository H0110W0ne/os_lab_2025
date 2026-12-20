"""Модульные тесты: проверяют операции без монтирования и без sudo."""

import errno
import stat
import tempfile
import unittest
from pathlib import Path

from database import Database
from sqlitefs import CHUNK_SIZE, SQLiteFS


class TestSQLiteFS(unittest.TestCase):
    def setUp(self):
        # У каждого теста собственная временная БД внутри папки проекта.
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.db_path = Path(self.temp.name) / "test.db"
        self.db = Database(self.db_path)
        self.fs = SQLiteFS(self.db, owner=lambda: (1000, 1000))

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def expect_errno(self, code, operation, *args):
        with self.assertRaises(OSError) as caught:
            operation(*args)
        self.assertEqual(caught.exception.errno, code)

    def test_root_exists(self):
        attr = self.fs.getattr("/")
        self.assertTrue(stat.S_ISDIR(attr["st_mode"]))
        self.assertEqual(attr["st_nlink"], 2)
        self.assertEqual(self.fs.readdir("/"), [".", ".."])

    def test_create_file(self):
        self.assertEqual(self.fs.create("/hello.txt", 0o644), 0)
        attr = self.fs.getattr("/hello.txt")
        self.assertTrue(stat.S_ISREG(attr["st_mode"]))
        self.assertEqual(stat.S_IMODE(attr["st_mode"]), 0o644)
        self.assertEqual(attr["st_size"], 0)
        self.assertEqual(attr["st_uid"], 1000)
        self.assertEqual(self.fs.open("/hello.txt", 0), 0)

    def test_write_and_read(self):
        self.fs.create("/x", 0o644)
        self.assertEqual(self.fs.write("/x", b"Hello, FUSE!", 0), 12)
        self.assertEqual(self.fs.read("/x", 100, 0), b"Hello, FUSE!")
        self.assertEqual(self.fs.read("/x", 4, 7), b"FUSE")
        self.assertEqual(self.fs.read("/x", 9, 50), b"")
        self.assertEqual(self.fs.getattr("/x")["st_size"], 12)

    def test_cross_chunk_write(self):
        self.fs.create("/big", 0o644)
        data = bytes(range(256)) * 40
        self.fs.write("/big", data, 0)
        self.fs.write("/big", b"XYZ", CHUNK_SIZE - 1)
        expected = data[:CHUNK_SIZE - 1] + b"XYZ" + data[CHUNK_SIZE + 2:]
        self.assertEqual(self.fs.read("/big", len(data) + 10, 0), expected)
        with self.db.transaction() as conn:
            chunks = conn.execute("SELECT chunk_index, length(data) FROM file_data"
                                  " ORDER BY chunk_index").fetchall()
        self.assertEqual([tuple(row) for row in chunks],
                         [(0, CHUNK_SIZE), (1, CHUNK_SIZE), (2, CHUNK_SIZE)])

    def test_sparse_file_and_empty_write(self):
        self.fs.create("/sparse", 0o644)
        self.assertEqual(self.fs.write("/sparse", b"", 8000), 0)
        self.assertEqual(self.fs.getattr("/sparse")["st_size"], 0)
        self.fs.write("/sparse", b"Z", CHUNK_SIZE * 2 + 3)
        self.assertEqual(self.fs.read("/sparse", 4, CHUNK_SIZE * 2), b"\0\0\0Z")
        with self.db.transaction() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM file_data").fetchone()[0], 1)

    def test_truncate(self):
        self.fs.create("/x", 0o644)
        self.fs.write("/x", b"A" * (CHUNK_SIZE * 2), 0)
        self.fs.truncate("/x", CHUNK_SIZE + 2)
        self.fs.truncate("/x", CHUNK_SIZE + 5)
        self.assertEqual(self.fs.read("/x", 5, CHUNK_SIZE), b"AA\0\0\0")
        self.fs.truncate("/x", CHUNK_SIZE)
        self.fs.truncate("/x", 0)
        self.assertEqual(self.fs.getattr("/x")["st_size"], 0)
        with self.db.transaction() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM file_data").fetchone()[0], 0)

    def test_directories_and_links(self):
        self.fs.mkdir("/dir", 0o755)
        self.fs.mkdir("/dir/sub", 0o700)
        self.fs.create("/dir/x", 0o644)
        self.fs.create("/dir/sub/y", 0o600)
        self.assertEqual(self.fs.readdir("/dir"), [".", "..", "sub", "x"])
        self.assertEqual(self.fs.getattr("/dir")["st_nlink"], 3)
        self.expect_errno(errno.ENOTEMPTY, self.fs.rmdir, "/dir")
        self.fs.unlink("/dir/sub/y")
        self.fs.rmdir("/dir/sub")
        self.assertEqual(self.fs.getattr("/dir")["st_nlink"], 2)
        self.fs.unlink("/dir/x")
        self.fs.rmdir("/dir")
        self.assertEqual(self.fs.readdir("/"), [".", ".."])

    def test_unlink_cascades(self):
        self.fs.create("/x", 0o644)
        self.fs.write("/x", b"data", 0)
        self.fs.unlink("/x")
        self.expect_errno(errno.ENOENT, self.fs.getattr, "/x")
        with self.db.transaction() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM file_data").fetchone()[0], 0)

    def test_rename_file(self):
        self.fs.create("/x", 0o644)
        self.fs.write("/x", b"data", 0)
        self.fs.rename("/x", "/y")
        self.expect_errno(errno.ENOENT, self.fs.getattr, "/x")
        self.assertEqual(self.fs.read("/y", 4, 0), b"data")
        self.assertEqual(self.fs.rename("/y", "/y"), 0)

    def test_rename_directory(self):
        self.fs.mkdir("/old_%", 0o755)
        self.fs.mkdir("/old_%/sub", 0o755)
        self.fs.create("/old_%/sub/x", 0o644)
        self.fs.write("/old_%/sub/x", b"data", 0)
        self.fs.mkdir("/target", 0o755)
        self.fs.rename("/old_%", "/target/new")
        self.assertEqual(self.fs.readdir("/target"), [".", "..", "new"])
        self.assertEqual(self.fs.read("/target/new/sub/x", 4, 0), b"data")
        self.assertEqual(self.fs.getattr("/target")["st_nlink"], 3)
        self.expect_errno(errno.ENOENT, self.fs.getattr, "/old_%")

    def test_rename_replaces_existing(self):
        self.fs.create("/x", 0o644)
        self.fs.create("/y", 0o644)
        self.fs.write("/x", b"new", 0)
        self.fs.write("/y", b"old", 0)
        self.fs.rename("/x", "/y")
        self.assertEqual(self.fs.read("/y", 3, 0), b"new")
        self.fs.mkdir("/a", 0o755)
        self.fs.mkdir("/b", 0o755)
        self.fs.rename("/a", "/b")
        self.assertEqual(self.fs.readdir("/"), [".", "..", "b", "y"])
        self.assertEqual(self.fs.getattr("/")["st_nlink"], 3)

    def test_rename_errors(self):
        self.fs.mkdir("/a", 0o755)
        self.fs.mkdir("/b", 0o755)
        self.fs.create("/b/file", 0o644)
        self.fs.create("/x", 0o644)
        self.expect_errno(errno.EBUSY, self.fs.rename, "/", "/root")
        self.expect_errno(errno.EINVAL, self.fs.rename, "/a", "/a/sub")
        self.expect_errno(errno.ENOTEMPTY, self.fs.rename, "/a", "/b")
        self.expect_errno(errno.EISDIR, self.fs.rename, "/x", "/b")
        self.expect_errno(errno.ENOTDIR, self.fs.rename, "/a", "/x")

    def test_permissions_owner_times(self):
        self.fs.create("/x", 0o644)
        self.fs.chmod("/x", 0o600)
        self.fs.chown("/x", 123, 456)
        self.fs.chown("/x", -1, 789)
        self.fs.chown("/x", 0xFFFFFFFF, -1)
        self.fs.utimens("/x", (100.0, 200.0))
        attr = self.fs.getattr("/x")
        self.assertTrue(stat.S_ISREG(attr["st_mode"]))
        self.assertEqual(stat.S_IMODE(attr["st_mode"]), 0o600)
        self.assertEqual((attr["st_uid"], attr["st_gid"]), (123, 789))
        self.assertEqual((attr["st_atime"], attr["st_mtime"]), (100.0, 200.0))
        self.fs.utimens("/x")
        self.assertGreater(self.fs.getattr("/x")["st_atime"], 100)

    def test_invalid_operations(self):
        self.fs.create("/x", 0o644)
        self.expect_errno(errno.ENOENT, self.fs.create, "/missing/x", 0o644)
        self.expect_errno(errno.ENOTDIR, self.fs.mkdir, "/x/dir", 0o755)
        self.expect_errno(errno.EEXIST, self.fs.create, "/x", 0o644)
        self.expect_errno(errno.EEXIST, self.fs.mkdir, "/x", 0o755)
        self.expect_errno(errno.ENOTDIR, self.fs.readdir, "/x")
        self.expect_errno(errno.EISDIR, self.fs.open, "/", 0)
        self.expect_errno(errno.ENOTDIR, self.fs.rmdir, "/x")
        self.expect_errno(errno.EBUSY, self.fs.rmdir, "/")
        self.expect_errno(errno.EINVAL, self.fs.read, "/x", 1, -1)
        self.expect_errno(errno.EINVAL, self.fs.write, "/x", b"x", -1)
        self.expect_errno(errno.EINVAL, self.fs.truncate, "/x", -1)

    def test_flush_release_fsync(self):
        self.fs.create("/x", 0o644)
        self.assertEqual(self.fs.flush("/x", 0), 0)
        self.assertEqual(self.fs.release("/x", 0), 0)
        self.assertEqual(self.fs.fsync("/x", False, 0), 0)

    def test_data_persists_after_reopening(self):
        self.fs.create("/persist", 0o644)
        self.fs.write("/persist", b"persistent", 0)
        self.db.close()
        self.db = Database(self.db_path)
        self.fs = SQLiteFS(self.db, owner=lambda: (1000, 1000))
        self.assertEqual(self.fs.read("/persist", 100, 0), b"persistent")
        self.assertEqual(self.fs.readdir("/"), [".", "..", "persist"])

    def test_rollback(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction() as conn:
                conn.execute("UPDATE files SET size=10 WHERE path='/'")
                raise RuntimeError("simulate failure")
        self.assertEqual(self.fs.getattr("/")["st_size"], 0)


if __name__ == "__main__":
    unittest.main()
