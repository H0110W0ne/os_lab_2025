"""Проверка алгоритмов без MinIO, Docker, подключения к AWS или FUSE."""
import tempfile
import unittest
from pathlib import Path
from benchmark.base import BenchmarkBase
from benchmark.filesystem import FilesystemBenchmark
from benchmark.metrics import percentile, summarize
from benchmark.workloads import measure, run_workloads, workload_parameters


class MemoryBackend(BenchmarkBase):
    def __init__(self, name, data):
        super().__init__(name)
        self.data = data

    def put(self, key, data):
        self.data[key] = data

    def get(self, key):
        return self.data[key]

    def read_range(self, key, offset, length):
        return self.data[key][offset:offset + length]


class TestBenchmark(unittest.TestCase):
    def test_percentiles(self):
        values = list(range(1, 101))
        self.assertEqual(percentile(values, .95), 95)
        self.assertEqual(percentile(values, .99), 99)
        self.assertIsNone(percentile([], .95))

    def test_metrics(self):
        samples = [{"ok": True, "bytes": 1_000_000, "latency_ms": 12},
                   {"ok": True, "bytes": 1_000_000, "latency_ms": 20},
                   {"ok": False, "bytes": 0, "latency_ms": 30}]
        result = summarize(samples, 2)
        self.assertEqual(result["throughput_mbps"], 1)
        self.assertEqual(result["iops"], 1)
        self.assertEqual(result["errors"], 1)
        self.assertEqual(result["latency_avg_ms"], 16)
        self.assertEqual(result["latency_p95_ms"], 20)
        self.assertEqual(result["latency_p99_ms"], 20)

    def test_failed_operation(self):
        def bad():
            raise ValueError("test failure")
        result, samples = measure([(bad, "key", 10)] * 10)
        self.assertEqual(result["errors"], 5)
        self.assertEqual(result["bytes"], 0)
        self.assertIn("ValueError", samples[0]["error"])
        self.assertIsNone(result["latency_avg_ms"])

    def test_filesystem_backend(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as temp:
            # Только для unit-теста без настоящей FUSE.
            backend = FilesystemBenchmark("local-test", temp, require_mount=False)
            backend.put("test.bin", b"abcde")
            self.assertEqual(backend.get("test.bin"), b"abcde")
            self.assertEqual(backend.read_range("test.bin", 2, 2), b"cd")
            with self.assertRaises(ValueError):
                backend.get("../outside")
            with self.assertRaises(RuntimeError):
                FilesystemBenchmark("unsafe", temp)

    def test_workloads_with_memory(self):
        storage, keys = {}, []
        native = MemoryBackend("native-test", storage)
        backend = MemoryBackend("fuse-test", storage)
        params = workload_parameters(quick=True)
        # Уменьшаем объёмы исключительно для модульного теста.
        params.update(large_count=2, large_size=16, small_count=3,
                      small_size=4, random_count=4, random_file_size=32,
                      random_block_size=4)
        results = list(run_workloads(backend, native, "test", params, keys))
        self.assertEqual([e["workload"] for e in results],
                         ["sequential_write", "sequential_read", "random_read", "small_files"])
        self.assertEqual([e["metrics"]["operations"] for e in results], [2, 2, 4, 3])
        self.assertEqual([e["metrics"]["bytes"] for e in results], [32, 32, 16, 12])
        self.assertTrue(all(e["metrics"]["errors"] == 0 for e in results))
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(set(keys), set(storage))


if __name__ == "__main__":
    unittest.main()
