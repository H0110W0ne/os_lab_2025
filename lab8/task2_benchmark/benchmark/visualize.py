"""Сравнительные графики только для результатов без ошибок."""
from pathlib import Path
from statistics import mean

WORKLOADS = ("sequential_write", "sequential_read", "random_read", "small_files")
BACKENDS = ("s3fs", "goofys", "boto3")
COLORS = ("#007d88", "#ea8c36", "#4655a5")


def create_charts(entries, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    output = Path(output)
    valid = [e for e in entries if e["metrics"]["errors"] == 0]

    for metric, title, ylabel in [
        ("throughput_mbps", "Throughput comparison", "MB/s"),
        ("iops", "Operations per second", "IOPS"),
        ("latency_avg_ms", "Average latency", "ms"),
        ("latency_p95_ms", "95th percentile latency", "ms"),
        ("latency_p99_ms", "99th percentile latency", "ms"),
    ]:
        fig, axes = plt.subplots(2, 2, figsize=(11, 7))
        for ax, workload in zip(axes.flat, WORKLOADS):
            for i, backend in enumerate(BACKENDS):
                values = [e["metrics"][metric] for e in valid
                          if e["workload"] == workload and e["backend"] == backend
                          and e["metrics"][metric] is not None]
                if values:
                    value = mean(values)
                    ax.bar(i, value, color=COLORS[i], width=.7)
                    ax.annotate(f"{value:.2f}", (i, value), xytext=(0, 4),
                                textcoords="offset points", ha="center", fontsize=9)
                else:
                    ax.text(i, .05, "N/A", transform=ax.get_xaxis_transform(),
                            ha="center", color="#994444")
            ax.set_xticks(np.arange(len(BACKENDS)), BACKENDS)
            ax.set_title(workload.replace("_", " ").title())
            ax.set_ylabel(ylabel)
            ax.margins(y=.2)
            ax.grid(axis="y", alpha=.2)
        fig.suptitle(title, fontsize=15)
        fig.tight_layout()
        fig.savefig(output / f"{metric}.png", dpi=150)
        plt.close(fig)
