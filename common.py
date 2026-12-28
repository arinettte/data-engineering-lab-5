"""Общие настройки и функции для всех скриптов лабораторной работы 3."""
import os
import re

ENDPOINT = os.environ.get("S3_ENDPOINT", "http://localhost:9000")
ACCESS_KEY = os.environ.get("S3_ACCESS_KEY", "rustfsadmin")
SECRET_KEY = os.environ.get("S3_SECRET_KEY", "rustfsadmin")
BUCKET = "hh-lake"
KEY = "it_vacancies_2024.csv"
LOCAL_CSV = os.path.expanduser("~/rustfs-lab/dataset/it_vacancies_2024.csv")

# Условие варианта: роль + Go/Golang в названии вакансии.
VARIANT_ROLE = "Программист, разработчик"
# ASCII-границы слова: одинаково работают в Python re и в DuckDB (RE2).
VARIANT_RE = re.compile(r"\b(go|golang)\b", re.ASCII | re.IGNORECASE)
VARIANT_RE_SQL = r"(?i)\b(go|golang)\b"

ALIASES = {"golang": "go"}
SEP = " | "


def s3_client():
    import boto3
    from botocore.config import Config
    return boto3.client(
        "s3", endpoint_url=ENDPOINT,
        aws_access_key_id=ACCESS_KEY, aws_secret_access_key=SECRET_KEY,
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}))


def is_variant(role, name):
    return role == VARIANT_ROLE and VARIANT_RE.search(name or "") is not None


def parse_skills(raw):
    """'Go; golang; SQL ' -> ['go', 'sql'] (уникальные, отсортированные)."""
    if not raw:
        return []
    out = set()
    for s in raw.split(";"):
        s = s.strip().lower()
        if s:
            out.add(ALIASES.get(s, s))
    return sorted(out)


def salary_rur(sal_from, sal_to, currency):
    """Зарплата вакансии в RUR: среднее from/to или единственная граница."""
    if currency != "RUR":
        return None
    f = float(sal_from) if sal_from not in ("", None) else None
    t = float(sal_to) if sal_to not in ("", None) else None
    if f is not None and t is not None:
        return (f + t) / 2
    return f if f is not None else t
