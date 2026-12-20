"""Точка запуска: инициализация MinIO и полный бенчмарк."""
import argparse
import csv
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .filesystem import FilesystemBenchmark
from .native_s3 import NativeS3Benchmark
from .visualize import create_charts
from .workloads import workload_parameters, run_workloads


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true", help="create benchmark bucket")
    parser.add_argument("--quick", action="store_true", help="short smoke test")
    parser.add_argument("--repeats", type=int, default=1)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 3:
        parser.error("--repeats must be between 1 and 3")

    native = NativeS3Benchmark()
    native.init_bucket()
    if args.init:
        print("MinIO ready; bucket lab8-benchmark exists.")
        return 0

    root = Path(__file__).resolve().parent.parent
    backends = [
        FilesystemBenchmark("s3fs", root / "runtime" / "s3fs"),
        FilesystemBenchmark("goofys", root / "runtime" / "goofys"),
        native,
    ]
    params = workload_parameters(args.quick)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{stamp}-{uuid4().hex[:8]}"
    output = root / "results" / run_id
    output.mkdir(parents=True, exist_ok=False)
    entries, keys, failures = [], [], []
    print("Mode:", "QUICK (not report results)" if args.quick else "FULL")
    print("Output:", output)
    try:
        for repeat in range(1, args.repeats + 1):
            # Меняем порядок методов на повторе, чтобы снизить эффект порядка.
            order = backends[repeat - 1:] + backends[:repeat - 1]
            for backend in order:
                prefix = f"bench-{run_id}-r{repeat}-{backend.name}"
                try:
                    for result in run_workloads(backend, native, prefix, params, keys):
                        result["repeat"] = repeat
                        entries.append(result)
                        m = result["metrics"]
                        print(f"{backend.name:6} {result['workload']:17} "
                              f"{m['throughput_mbps']:.3f} MB/s | "
                              f"{m['iops']:.2f} IOPS | errors={m['errors']}", flush=True)
                except Exception as exc:
                    message = f"{backend.name}, repeat {repeat}: {type(exc).__name__}: {exc}"
                    failures.append(message)
                    print(message, file=sys.stderr)
    finally:
        # Сохраняем частичные результаты даже при Ctrl+C или ошибке.
        metadata = {"run_id": run_id, "quick": args.quick, "parameters": params,
                    "platform": platform.platform(), "python": platform.python_version(),
                    "repeats": args.repeats, "failures": failures, "entries": entries}
        (output / "raw_results.json").write_text(json.dumps(metadata, indent=2),
                                                encoding="utf-8")
        columns = ["backend", "workload", "repeat", "operations", "successes", "errors",
                   "bytes", "elapsed_s", "throughput_mbps", "iops", "latency_avg_ms",
                   "latency_p95_ms", "latency_p99_ms"]
        with (output / "summary.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=columns)
            writer.writeheader()
            for e in entries:
                writer.writerow(dict(backend=e["backend"], workload=e["workload"],
                                     repeat=e["repeat"], **e["metrics"]))
        try:
            native.remove_own_keys(keys)
        except Exception as exc:
            print("Cleanup warning:", exc, file=sys.stderr)
            failures.append(str(exc))
            (output / "raw_results.json").write_text(json.dumps(metadata, indent=2),
                                                    encoding="utf-8")
        create_charts(entries, output)
        print("Saved raw_results.json, summary.csv and five graphs.")
    if failures or len(entries) != args.repeats * 12 or any(
            e["metrics"]["errors"] for e in entries):
        print("Incomplete/failed results: do not use as successful benchmark.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
