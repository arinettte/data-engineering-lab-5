import csv
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from common import is_variant, parse_skills
from mapreduce import get_size, mapper, read_header, verified_get, write_pairs


class TestMapReduce(unittest.TestCase):
    def test_variant(self):
        self.assertTrue(is_variant("Программист, разработчик", "Backend Golang developer"))
        self.assertFalse(is_variant("Программист, разработчик", "Django"))
        self.assertFalse(is_variant("Аналитик", "Go"))
        self.assertEqual(parse_skills(" Go; golang;SQL; SQL;  "), ["go", "sql"])

    def test_chunk_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.csv"
            with path.open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f, lineterminator="\n")
                w.writerow(["source", "id", "status", "date", "role", "name",
                            "key_skills", "description"])
                w.writerow(["hh", 1, "active", "2024-01-01", "Программист, разработчик",
                            "Go engineer", "go;Golang;SQL", "first line\nsecond line"])
                w.writerow(["hh", 2, "active", "2024-01-01", "Программист, разработчик",
                            "Golang", "Go;SQL;Docker", 'text with "quotes"'])
                w.writerow(["hh", 3, "active", "2024-01-01", "Аналитик",
                            "Go", "go;sql", "ignored"])
                w.writerow(["hh", 4, "active", "2024-01-02", "Программист, разработчик",
                            "Go", "", "empty skills"])
            size = get_size(str(path))
            header = read_header(str(path), size)
            expected = (4, 3, 2, Counter({"go | sql": 2, "docker | go": 1, "docker | sql": 1}))
            for chunk in (1, 17, 101, size):
                n = nv = nsk = 0
                pairs = Counter()
                for start in range(0, size, chunk):
                    a, b, c, d = mapper(str(path), size, start, min(start+chunk, size), header)
                    n += a
                    nv += b
                    nsk += c
                    pairs.update(d)
                self.assertEqual((n, nv, nsk, pairs), expected)

    @patch("mapreduce.get_once", side_effect=[b"bad", b"abc", b"abc"])
    def test_verified_range(self, mock):
        self.assertEqual(verified_get(0, 3), b"abc")
        self.assertEqual(mock.call_count, 3)

    @patch("mapreduce.get_once", side_effect=[b"abc", b"bad"])
    def test_bad_ranges(self, mock):
        with self.assertRaises(IOError):
            verified_get(0, 3, tries=2)

    def test_sorted_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            write_pairs(str(path), Counter({"z": 1, "b": 2, "a": 2}))
            self.assertEqual(path.read_text().splitlines(), ["combo,cnt", "a,2", "b,2", "z,1"])


if __name__ == "__main__":
    unittest.main()
