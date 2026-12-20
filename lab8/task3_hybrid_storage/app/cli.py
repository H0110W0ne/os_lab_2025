"""Интерактивная демонстрация гибридного хранилища в контейнере s3fs."""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .backends import DirectoryStorage
from .hybrid_storage import DAY, HybridStorageManager, MetadataStore, PeriodicMigrator, StorageTier
from .s3_backend import S3ArchiveStorage, make_client


def print_status(manager):
    rows = manager.status()
    print(f"{'FILE':24} {'TIER':8} {'BYTES':>8} {'AGE(days)':>10} {'ACCESSES':>9}")
    totals = {tier: [0, 0] for tier in StorageTier}
    for meta in rows:
        age = max(0, manager.clock() - meta.last_accessed) / DAY
        print(f"{meta.filename:24} {meta.tier.value:8} {meta.size:8} {age:10.2f} "
              f"{meta.access_count:9}")
        totals[meta.tier][0] += 1
        totals[meta.tier][1] += meta.size
    print("TOTALS:")
    for tier, (count, size) in totals.items():
        print(f"  {tier.value}: {count} file(s), {size} byte(s)")


def print_locations(manager):
    for name, locations in manager.physical_locations().items():
        flags = "  ".join(f"{tier}={'yes' if present else 'no'}"
                          for tier, present in locations.items())
        print(f"{name}: {flags}")


def show_help(demo):
    print("Commands: put <file> <text> | get <file> | status | physical | events")
    print("          migrate | help | exit")
    if demo:
        print("          age <file> <days> (demo metadata only)")


def interactive(manager, args):
    worker = PeriodicMigrator(manager, interval=args.interval,
                             notify=lambda text: print("\n" + text, flush=True))
    worker.start()
    print(f"Hybrid storage ready. Auto migration check: every {args.interval:g} s")
    show_help(args.demo_age)
    try:
        while True:
            try:
                line = input("hybrid> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            parts = line.split(maxsplit=2)
            if not parts:
                continue
            command = parts[0].lower()
            try:
                if command == "exit":
                    break
                elif command == "help":
                    show_help(args.demo_age)
                elif command == "put" and len(parts) == 3:
                    meta = manager.put(parts[1], parts[2].encode("utf-8"))
                    print(f"PUT OK: {meta.filename}, {meta.size} bytes, {meta.tier.value}")
                elif command == "get" and len(parts) == 2:
                    data = manager.get(parts[1])
                    print("GET OK:", data.decode("utf-8", errors="replace"))
                    print("Current tier: HOT")
                elif command == "status":
                    print_status(manager)
                elif command == "physical":
                    print_locations(manager)
                elif command == "events":
                    for event in manager.store.recent_events():
                        stamp = datetime.fromtimestamp(event["time"], timezone.utc).isoformat()
                        print(stamp, json.dumps({k: v for k, v in event.items() if k != "time"},
                                                ensure_ascii=False))
                elif command == "migrate":
                    messages = manager.migrate()
                    print("\n".join(messages) if messages else "No migration needed")
                elif command == "age" and len(parts) == 3 and args.demo_age:
                    manager.mark_age_for_demo(parts[1], float(parts[2]))
                    print("Demo last_accessed changed; wait for automatic migration.")
                else:
                    print("Unknown or incomplete command. Type help.")
            except Exception as exc:
                print(f"ERROR: {type(exc).__name__}: {exc}")
    finally:
        worker.stop()
        print("Manager stopped. Metadata and data are saved.")


def main():
    # Этот модуль запускается только в Linux-контейнере.
    import fcntl
    parser = argparse.ArgumentParser()
    parser.add_argument("--interval", type=float, default=5)
    parser.add_argument("--cold-delay", type=float, default=2)
    parser.add_argument("--demo-age", action="store_true",
                        help="enable synthetic last-access age in the demo")
    args = parser.parse_args()
    if not (0.1 <= args.interval <= 3600 and 0 <= args.cold_delay <= 60):
        parser.error("interval: 0.1..3600 seconds; cold delay: 0..60 seconds")

    # Один экземпляр CLI на том метаданных: исключаем межпроцессные гонки.
    with (Path("/data/meta") / "manager.lock").open("a") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another manager is already running. Exit it first.", file=sys.stderr)
            return 1
        manager = HybridStorageManager(
            {StorageTier.HOT: DirectoryStorage("/data/hot"),
             StorageTier.WARM: DirectoryStorage("/data/warm", require_mount=True),
             StorageTier.COLD: S3ArchiveStorage(make_client(), "hybrid-archive")},
            MetadataStore("/data/meta"), cold_delay=args.cold_delay,
        )
        interactive(manager, args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
