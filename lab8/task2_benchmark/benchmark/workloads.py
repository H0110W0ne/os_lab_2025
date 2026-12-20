"""Четыре сопоставимые нагрузки. Время подготовки данных не измеряется."""
import random
import time
from .metrics import summarize

MIB = 1024 * 1024
BLOCK = 4096


def workload_parameters(quick=False):
    return {
        "large_count": 5 if quick else 100,
        "large_size": MIB,
        "small_count": 20 if quick else 1000,
        "small_size": BLOCK,
        "random_count": 20 if quick else 1000,
        "random_file_size": 4 * MIB,
        "random_block_size": BLOCK,
        "random_seed": 42,
    }


def bytes_pattern(size, seed):
    # Псевдослучайные данные, одинаковые между методами; вне замера.
    return random.Random(seed).randbytes(size)


def measure(operations):
    samples = []
    started = time.perf_counter()
    consecutive_errors = 0
    for action, key, byte_count in operations:
        start = time.perf_counter_ns()
        try:
            action()
            error = None
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        latency = (time.perf_counter_ns() - start) / 1_000_000
        samples.append({"key": key, "bytes": byte_count if error is None else 0,
                        "latency_ms": latency, "ok": error is None, "error": error})
        consecutive_errors = consecutive_errors + 1 if error is not None else 0
        # Не продолжаем сотни запросов к недоступному хранилищу.
        if consecutive_errors >= 5:
            break
    return summarize(samples, time.perf_counter() - started), samples


def checked_read(backend, key, expected, offset=None):
    if offset is None:
        data = backend.get(key)
    else:
        data = backend.read_range(key, offset, len(expected))
    if data != expected:
        raise IOError(f"Data mismatch: {key}")


def run_workloads(backend, native, prefix, parameters, own_keys):
    """Префикс уникален для метода, повтора и запуска; cleanup только по own_keys."""
    p = parameters
    large = bytes_pattern(p["large_size"], 11)
    small = bytes_pattern(p["small_size"], 22)
    random_file = bytes_pattern(p["random_file_size"], 33)

    def keys(kind, count):
        result = [f"{prefix}-{kind}-{i:05}" for i in range(count)]
        own_keys.extend(result)
        return result

    def run(name, operations):
        backend.check_ready()
        summary, samples = measure(operations)
        backend.check_ready()
        return {"backend": backend.name, "workload": name,
                "metrics": summary, "samples": samples}

    def validate_writes(result, expected):
        # Проверяем доступность записанных объектов через независимый API.
        # Это делается после измерения и не увеличивает latency/throughput.
        for sample in result["samples"]:
            if sample["ok"]:
                try:
                    checked_read(native, sample["key"], expected)
                except Exception as exc:
                    sample.update(ok=False, bytes=0, error=f"Verification: {exc}")
        result["metrics"] = summarize(result["samples"], result["metrics"]["elapsed_s"])
        return result

    # Последовательная запись новых файлов (закрытие файла включено во время).
    write_keys = keys("write", p["large_count"])
    yield validate_writes(run("sequential_write",
              [(lambda k=k: backend.put(k, large), k, len(large)) for k in write_keys]), large)

    # Чтение отдельных новых объектов: заранее записываем их через API,
    # чтобы предварительная запись не прогрела FUSE-кэш конкретного метода.
    read_keys = keys("read", p["large_count"])
    for key in read_keys:
        native.put(key, large)
    yield run("sequential_read",
              [(lambda k=k: checked_read(backend, k, large), k, len(large)) for k in read_keys])

    # Случайное чтение, а не random write: goofys не поддерживает случайную запись.
    random_key = keys("random", 1)[0]
    native.put(random_key, random_file)
    rng = random.Random(p["random_seed"])
    offsets = [rng.randrange(p["random_file_size"] // p["random_block_size"])
               * p["random_block_size"] for _ in range(p["random_count"])]
    yield run("random_read",
              [(lambda off=off: checked_read(
                  backend, random_key, random_file[off:off + p["random_block_size"]], off),
                f"{random_key}@{off}", p["random_block_size"]) for off in offsets])

    # Каждый маленький файл — одна операция: создание, запись, закрытие.
    small_keys = keys("small", p["small_count"])
    yield validate_writes(run("small_files",
              [(lambda k=k: backend.put(k, small), k, len(small)) for k in small_keys]), small)
