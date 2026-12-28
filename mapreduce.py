"""Чтение чанков из ДЗ 3 и подсчёт пар навыков."""
import csv
import hashlib
import io
import itertools
import os
import re
from collections import Counter

from common import BUCKET, KEY, SEP, is_variant, parse_skills, s3_client

csv.field_size_limit(10 ** 9)
MARKER = re.compile(rb"\n[a-z]+,\d+,[a-z_]+,\d{4}-\d{2}-\d{2},")
EXTRA = 1 << 20  # докачка хвоста, если запись длиннее прочитанного

_client = None


def get_size(local):
    if local:
        import os
        return os.path.getsize(local)
    return s3_client().head_object(Bucket=BUCKET, Key=KEY)["ContentLength"]


def read_range(local, start, end):
    """Байты [start, end) (end не включая)."""
    if end <= start:
        return b""
    if local:
        with open(local, "rb") as f:
            f.seek(start)
            return f.read(end - start)
    return verified_get(start, end)


def get_once(start, end):
    global _client
    if _client is None:
        _client = s3_client()
    r = _client.get_object(Bucket=BUCKET, Key=KEY,
                           Range=f"bytes={start}-{end - 1}")
    with r["Body"] as stream:
        body = stream.read()
    if len(body) != end - start:
        raise IOError(f"получено {len(body)} Б вместо {end - start} Б")
    return body


def verified_get(start, end, tries=6):
    """RustFS иногда отдаёт повреждённый диапазон (другая длина или
    испорченное содержимое). Читаем дважды и принимаем данные, только если
    хэши двух чтений совпали."""
    prev_hash = None
    for _ in range(tries):
        try:
            data = get_once(start, end)
        except Exception as e:  # неверная длина, обрыв
            print(f"[!] чтение {start}-{end}: {e}", flush=True)
            continue
        h = hashlib.md5(data).digest()
        if h == prev_hash:
            return data
        if prev_hash is not None:
            print(f"[!] чтения {start}-{end} не совпали, перечитываем", flush=True)
        prev_hash = h
    raise IOError(f"не удалось получить согласованные данные {start}-{end}")


def chunk_records(local, size, start, end):
    """Тексты записей, начало которых лежит в [start, end)."""
    base = max(0, start - 1)
    stop = min(size, end + EXTRA)
    data = read_range(local, base, stop)
    while True:
        # начало записи = позиция после "\n" маркера (абсолютная)
        starts = [base + m.start() + 1 for m in MARKER.finditer(data)]
        nxt = [p for p in starts if p >= end]
        if nxt or stop >= size:
            break
        new_stop = min(size, stop + EXTRA)
        data += read_range(local, stop, new_stop)
        stop = new_stop
    own = [p for p in starts if start <= p < end]
    if not own:
        return ""
    lo = own[0] - base
    hi = (nxt[0] - base) if nxt else len(data)
    return data[lo:hi].decode("utf-8")



CHUNK = 64 << 20
EXPECTED_SIZE = 847619384
EXPECTED_ROWS = 229388
EXPECTED_VARIANT = 2546
EXPECTED_WITH_SKILLS = 1887


def read_header(local, size):
    raw = read_range(local, 0, min(size, 8192))
    return next(csv.reader([raw.split(b"\n", 1)[0].decode("utf-8").rstrip("\r")]))


def mapper(local, size, start, end, header):
    text = chunk_records(local, size, start, end)
    ix = {c: i for i, c in enumerate(header)}
    n = nv = nsk = 0
    pairs = Counter()
    for row in csv.reader(io.StringIO(text, newline="")):
        if not row:
            continue
        n += 1
        if not is_variant(row[ix["role"]], row[ix["name"]]):
            continue
        nv += 1
        skills = parse_skills(row[ix["key_skills"]])
        if not skills:
            continue
        nsk += 1
        for combo in itertools.combinations(skills, 2):
            pairs[SEP.join(combo)] += 1
    return n, nv, nsk, pairs


def write_pairs(path, pairs):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["combo", "cnt"])
        w.writerows(sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0])))


def check_counts(n, nv, nsk):
    print(f"Записей: {n}; вакансий варианта: {nv}; с навыками: {nsk}", flush=True)
    if (n, nv, nsk) != (EXPECTED_ROWS, EXPECTED_VARIANT, EXPECTED_WITH_SKILLS):
        raise ValueError("Число записей / вакансий не совпало с ДЗ 3")


def check_size(size):
    if size != EXPECTED_SIZE:
        raise ValueError(f"Размер файла {size} вместо {EXPECTED_SIZE} Б")


def memory_peak():
    # Пик памяти cgroup контейнера, а не периодическая выборка kubectl top.
    paths = []
    try:
        with open("/proc/self/cgroup") as f:
            for line in f:
                _, controllers, relative = line.strip().split(":", 2)
                relative = relative.lstrip("/")
                if not controllers:
                    paths.append(os.path.join("/sys/fs/cgroup", relative, "memory.peak"))
                elif "memory" in controllers.split(","):
                    paths.append(os.path.join("/sys/fs/cgroup/memory", relative,
                                              "memory.max_usage_in_bytes"))
    except (OSError, ValueError):
        pass
    paths.extend(("/sys/fs/cgroup/memory.peak",
                  "/sys/fs/cgroup/memory/memory.max_usage_in_bytes",
                  "/sys/fs/cgroup/memory.max_usage_in_bytes"))
    for path in dict.fromkeys(paths):
        try:
            with open(path) as f:
                peak = int(f.read().strip())
            if peak > 0:
                limit_path = path.replace("memory.peak", "memory.max").replace(
                    "memory.max_usage_in_bytes", "memory.limit_in_bytes")
                try:
                    with open(limit_path) as f:
                        print(f"memory_limit_bytes={f.read().strip()}", flush=True)
                except OSError:
                    pass
                print(f"memory_peak_source={path}", flush=True)
                print(f"memory_peak_bytes={peak}", flush=True)
                return peak
        except (OSError, ValueError):
            pass
    print("memory_peak_unavailable", flush=True)
    return None
