"""Последовательный Job, mapper Indexed Job и отдельный reducer."""
import argparse
import hashlib
import json
import os
import time
from collections import Counter

from common import BUCKET, KEY, s3_client
from mapreduce import (CHUNK, check_counts, check_size, get_size, mapper,
                       memory_peak, read_header, write_pairs)


def local(job):
    size = get_size(job.local)
    check_size(size)
    header = read_header(job.local, size)
    n = nv = nsk = 0
    pairs = Counter()
    for index, start in enumerate(range(0, size, CHUNK)):
        a, b, c, counts = mapper(job.local, size, start, min(start + CHUNK, size), header)
        n += a
        nv += b
        nsk += c
        pairs.update(counts)
        print(f"Чанк {index}: записей={a}, вакансий варианта={b}", flush=True)
    check_counts(n, nv, nsk)
    write_pairs(job.out, pairs)


def prefix(run_id):
    return f"lab5/{run_id}"


def map_part(job):
    index = int(os.environ["JOB_COMPLETION_INDEX"])
    size = get_size(None)
    check_size(size)
    start = index * CHUNK
    end = min(start + CHUNK, size)
    if not 0 <= start < end:
        raise ValueError(f"Некорректный индекс {index}")
    n, nv, nsk, pairs = mapper(None, size, start, end, read_header(None, size))
    data = dict(index=index, size=size, start=start, end=end,
                records=n, variant=nv, with_skills=nsk, pairs=dict(pairs))
    key = f"{prefix(job.run_id)}/parts/{index:03d}.json"
    s3_client().put_object(Bucket=BUCKET, Key=key,
                           Body=json.dumps(data, ensure_ascii=False).encode("utf-8"))
    print(f"Чанк {index}: байты [{start}, {end}), записей={n}, "
          f"вакансий варианта={nv}, пар={len(pairs)}; s3://{BUCKET}/{key}")


def reduce(job):
    client = s3_client()
    size = get_size(None)
    check_size(size)
    n = nv = nsk = 0
    pairs = Counter()
    for index, start in enumerate(range(0, size, CHUNK)):
        key = f"{prefix(job.run_id)}/parts/{index:03d}.json"
        response = client.get_object(Bucket=BUCKET, Key=key)
        with response["Body"] as body:
            part = json.load(body)
        expected = (index, size, start, min(start + CHUNK, size))
        if tuple(part[k] for k in ("index", "size", "start", "end")) != expected:
            raise ValueError(f"Неверные метаданные чанка {index}")
        a, b, c = (part[k] for k in ("records", "variant", "with_skills"))
        if not 0 <= c <= b <= a or any(type(v) is not int or v <= 0
                                      for v in part["pairs"].values()):
            raise ValueError(f"Неверные счётчики чанка {index}")
        n += a
        nv += b
        nsk += c
        pairs.update(part["pairs"])
        print(f"Принят чанк {index}: {a} записей")
    check_counts(n, nv, nsk)
    write_pairs(job.out, pairs)
    client.upload_file(job.out, BUCKET, f"{prefix(job.run_id)}/mr_pairs.csv")
    print(f"Результат: s3://{BUCKET}/{prefix(job.run_id)}/mr_pairs.csv")


def upload(job):
    size = os.path.getsize(job.local)
    check_size(size)
    client = s3_client()
    # TCP readiness не всегда означает, что S3 уже отвечает на запросы.
    for i in range(10):
        try:
            buckets = client.list_buckets()["Buckets"]
            break
        except Exception as exc:
            if i == 9:
                raise
            print(f"S3 ещё недоступен: {type(exc).__name__}", flush=True)
            time.sleep(2)
    if BUCKET not in [b["Name"] for b in buckets]:
        client.create_bucket(Bucket=BUCKET)
    client.upload_file(job.local, BUCKET, KEY)
    stored = client.head_object(Bucket=BUCKET, Key=KEY)["ContentLength"]
    if stored != size:
        raise ValueError(f"Размер объекта: {stored} вместо {size}")
    print(f"CSV: s3://{BUCKET}/{KEY}, размер {stored} Б")
    # Проверяем целостность загруженного объекта без чтения целого CSV в память.
    from mapreduce import read_range
    local_hash = hashlib.sha256()
    remote_hash = hashlib.sha256()
    with open(job.local, "rb") as f:
        for start in range(0, size, CHUNK):
            local_hash.update(f.read(CHUNK))
            remote_hash.update(read_range(None, start, min(start + CHUNK, size)))
    if local_hash.digest() != remote_hash.digest():
        raise ValueError("SHA-256 объекта не совпал с локальным CSV")
    print(f"SHA-256: {remote_hash.hexdigest()} (совпадает)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["local", "map", "reduce", "upload"])
    ap.add_argument("--local", default="/data/input.csv")
    ap.add_argument("--out", default="/data/pairs.csv")
    ap.add_argument("--run-id", default=os.environ.get("RUN_ID"))
    args = ap.parse_args()
    if args.mode in ("map", "reduce") and not args.run_id:
        ap.error("нужен RUN_ID")
    t0 = time.perf_counter()
    print(f"mode={args.mode}", flush=True)
    {"local": local, "map": map_part, "reduce": reduce, "upload": upload}[args.mode](args)
    print(f"elapsed_seconds={time.perf_counter() - t0:.3f}", flush=True)
    memory_peak()
