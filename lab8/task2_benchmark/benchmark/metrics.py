"""Расчёт скорости, IOPS, задержек и перцентилей."""
from math import ceil


def percentile(values, fraction):
    """Метод ближайшего ранга: p95 = значение на позиции ceil(0.95*n)."""
    if not values:
        return None
    values = sorted(values)
    return values[max(0, ceil(len(values) * fraction) - 1)]


def summarize(samples, elapsed):
    successful = [s for s in samples if s["ok"]]
    latencies = [s["latency_ms"] for s in successful]
    total_bytes = sum(s["bytes"] for s in successful)
    return {
        "operations": len(samples),
        "successes": len(successful),
        "errors": len(samples) - len(successful),
        "bytes": total_bytes,
        "elapsed_s": elapsed,
        "throughput_mbps": total_bytes / 1_000_000 / elapsed if elapsed else None,
        "iops": len(successful) / elapsed if elapsed else None,
        "latency_avg_ms": sum(latencies) / len(latencies) if latencies else None,
        "latency_p95_ms": percentile(latencies, .95),
        "latency_p99_ms": percentile(latencies, .99),
    }
