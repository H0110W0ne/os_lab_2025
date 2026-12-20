"""Тесты политики и сохранности данных без Docker, FUSE и настоящего S3."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app.backends import DirectoryStorage
from app.hybrid_storage import HybridStorageManager, MetadataStore, PeriodicMigrator, StorageTier


class TestHybridStorage(unittest.TestCase):
    def setUp(self):
        # Временные файлы создаются исключительно в папке проекта.
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.root = Path(self.temp.name)
        self.storages = {}
        for tier in StorageTier:
            folder = self.root / tier.value.lower()
            folder.mkdir()
            # В unit-тестах все уровни - обычные тестовые каталоги.
            self.storages[tier] = DirectoryStorage(folder)
        self.meta_dir = self.root / "metadata"
        self.meta_dir.mkdir()
        self.store = MetadataStore(self.meta_dir)
        self.delays = []
        self.manager = self.new_manager()

    def tearDown(self):
        self.temp.cleanup()

    def new_manager(self):
        return HybridStorageManager(self.storages, self.store,
                                    clock=lambda: 1_700_000_000.0,
                                    sleep=self.delays.append)

    def put_file(self):
        self.manager.put("video.txt", b"Hello hybrid")

    def tier(self):
        return self.manager.status()[0].tier

    def move_warm(self):
        self.manager.mark_age_for_demo("video.txt", 8)
        return self.manager.migrate()

    def move_cold(self):
        self.manager.mark_age_for_demo("video.txt", 31)
        return self.manager.migrate()

    def test_put_hot(self):
        self.put_file()
        meta = self.manager.status()[0]
        self.assertEqual(meta.tier, StorageTier.HOT)
        self.assertEqual(meta.size, 12)
        self.assertEqual(meta.access_count, 1)
        self.assertEqual(self.storages[StorageTier.HOT].read("video.txt"), b"Hello hybrid")
        self.assertEqual(self.manager.physical_locations()["video.txt"],
                         {"HOT": True, "WARM": False, "COLD": False})

    def test_hot_read_updates_access(self):
        self.put_file()
        self.manager.mark_age_for_demo("video.txt", 2)
        self.assertEqual(self.manager.get("video.txt"), b"Hello hybrid")
        self.assertEqual(self.manager.status()[0].access_count, 2)
        self.assertEqual(self.manager.status()[0].last_accessed, 1_700_000_000.0)

    def test_policy_boundaries(self):
        self.put_file()
        self.manager.mark_age_for_demo("video.txt", 7)
        self.assertEqual(self.manager.migrate(), [])
        self.assertEqual(self.tier(), StorageTier.HOT)
        self.move_warm()
        self.manager.mark_age_for_demo("video.txt", 30)
        self.assertEqual(self.manager.migrate(), [])
        self.assertEqual(self.tier(), StorageTier.WARM)

    def test_hot_to_warm(self):
        self.put_file()
        self.assertIn("HOT -> WARM", self.move_warm()[0])
        self.assertEqual(self.tier(), StorageTier.WARM)
        self.assertFalse(self.storages[StorageTier.HOT].exists("video.txt"))
        self.assertEqual(self.storages[StorageTier.WARM].read("video.txt"), b"Hello hybrid")

    def test_warm_to_cold(self):
        self.put_file()
        self.move_warm()
        self.assertIn("WARM -> COLD", self.move_cold()[0])
        self.assertEqual(self.tier(), StorageTier.COLD)
        self.assertEqual(self.manager.physical_locations()["video.txt"],
                         {"HOT": False, "WARM": False, "COLD": True})

    def test_does_not_skip_tier(self):
        self.put_file()
        self.manager.mark_age_for_demo("video.txt", 31)
        self.manager.migrate()
        self.assertEqual(self.tier(), StorageTier.WARM)
        self.manager.migrate()
        self.assertEqual(self.tier(), StorageTier.COLD)

    def test_warm_promotion(self):
        self.put_file()
        self.move_warm()
        self.assertEqual(self.manager.get("video.txt"), b"Hello hybrid")
        self.assertEqual(self.tier(), StorageTier.HOT)
        self.assertEqual(self.delays, [])
        self.assertFalse(self.storages[StorageTier.WARM].exists("video.txt"))

    def test_cold_restore(self):
        self.put_file()
        self.move_warm()
        self.move_cold()
        self.assertEqual(self.manager.get("video.txt"), b"Hello hybrid")
        self.assertEqual(self.tier(), StorageTier.HOT)
        self.assertEqual(self.delays, [2])
        self.assertFalse(self.storages[StorageTier.COLD].exists("video.txt"))
        self.assertIn("RESTORE", [event["action"] for event in self.store.recent_events()])

    def test_metadata_persistence(self):
        self.put_file()
        self.move_warm()
        self.move_cold()
        manager2 = self.new_manager()
        self.assertEqual(manager2.status()[0].tier, StorageTier.COLD)
        self.assertEqual(manager2.get("video.txt"), b"Hello hybrid")
        self.assertEqual(self.new_manager().status()[0].tier, StorageTier.HOT)

    def test_invalid_names_and_duplicates(self):
        self.put_file()
        with self.assertRaises(FileExistsError):
            self.manager.put("video.txt", b"overwrite")
        with self.assertRaises(ValueError):
            self.manager.put("../outside.txt", b"no")
        with self.assertRaises(FileNotFoundError):
            self.manager.get("missing.txt")
        with self.assertRaises(ValueError):
            self.manager.mark_age_for_demo("video.txt", -1)
        self.assertEqual(self.manager.get("video.txt"), b"Hello hybrid")

    def test_destination_failure_preserves_source(self):
        self.put_file()
        self.manager.mark_age_for_demo("video.txt", 8)
        with patch.object(self.storages[StorageTier.WARM], "write",
                          side_effect=OSError("simulated disk failure")):
            self.assertIn("ERROR", self.manager.migrate()[0])
        self.assertEqual(self.tier(), StorageTier.HOT)
        self.assertEqual(self.storages[StorageTier.HOT].read("video.txt"), b"Hello hybrid")

    def test_checksum_failure_preserves_source(self):
        self.put_file()
        self.manager.mark_age_for_demo("video.txt", 8)
        # Представим, что в месте назначения появилась чужая/повреждённая копия.
        self.storages[StorageTier.WARM].write("video.txt", b"wrong data")
        self.assertIn("Checksum/size mismatch", self.manager.migrate()[0])
        self.assertEqual(self.tier(), StorageTier.HOT)
        self.assertEqual(self.storages[StorageTier.HOT].read("video.txt"), b"Hello hybrid")

    def test_catalog_failure_preserves_source(self):
        self.put_file()
        self.manager.mark_age_for_demo("video.txt", 8)
        with patch.object(self.store, "save", side_effect=OSError("metadata failure")):
            self.assertIn("ERROR", self.manager.migrate()[0])
        self.assertEqual(self.tier(), StorageTier.HOT)
        self.assertTrue(self.storages[StorageTier.HOT].exists("video.txt"))
        self.assertTrue(self.storages[StorageTier.WARM].exists("video.txt"))
        # Повтор использует проверенную копию, затем фиксирует новое положение.
        self.manager.migrate()
        self.assertEqual(self.tier(), StorageTier.WARM)

    def test_cleanup_failure_retains_verified_data(self):
        self.put_file()
        self.manager.mark_age_for_demo("video.txt", 8)
        with patch.object(self.storages[StorageTier.HOT], "delete",
                          side_effect=OSError("cleanup failed")):
            self.manager.migrate()
        self.assertEqual(self.tier(), StorageTier.WARM)
        self.assertTrue(self.storages[StorageTier.HOT].exists("video.txt"))
        self.assertEqual(self.storages[StorageTier.WARM].read("video.txt"), b"Hello hybrid")
        self.assertIn("CLEANUP_WARNING", [e["action"] for e in self.store.recent_events()])

    def test_automatic_migration(self):
        self.put_file()
        self.manager.mark_age_for_demo("video.txt", 8)
        completed = threading.Event()
        messages = []
        def notify(message):
            messages.append(message)
            completed.set()
        worker = PeriodicMigrator(self.manager, interval=.01, notify=notify)
        worker.start()
        try:
            self.assertTrue(completed.wait(3), "automatic migration did not fire")
            self.assertIn("[AUTO] video.txt: HOT -> WARM", messages)
            self.assertEqual(self.tier(), StorageTier.WARM)
        finally:
            worker.stop()


if __name__ == "__main__":
    unittest.main()
