"""Сверка полного результата и топ-10 с ДЗ 3."""
import argparse
import csv


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = [(r["combo"], int(r["cnt"])) for r in csv.DictReader(f)]
    if len(dict(rows)) != len(rows):
        raise ValueError(f"Повторяющиеся ключи в {path}")
    return sorted(rows, key=lambda kv: (-kv[1], kv[0]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("actual", nargs="+")
    ap.add_argument("--ref", default="reference/mr_pairs.csv")
    args = ap.parse_args()
    ref = load(args.ref)
    ok = True
    print("Пара | ДЗ 3 | " + " | ".join(args.actual))
    actual = [load(path) for path in args.actual]
    for i, (key, n) in enumerate(ref[:10]):
        print(f"{key} | {n} | " + " | ".join(
            str(rows[i][1]) if i < len(rows) and rows[i][0] == key else
            (str(rows[i]) if i < len(rows) else "нет") for rows in actual))
    for path, rows in zip(args.actual, actual):
        top = rows[:10] == ref[:10]
        full = rows == ref
        print(f"{path}: top10_match={top}, full_match={full}, "
              f"уникальных пар={len(rows)} (ДЗ 3: {len(ref)})")
        ok &= top and full
    raise SystemExit(0 if ok else 1)
