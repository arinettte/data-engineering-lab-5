import io
import json
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import worker


class TestWorker(unittest.TestCase):
    def test_mapper_publishes_own_part(self):
        client = Mock()
        with patch.multiple(worker, CHUNK=10, get_size=Mock(return_value=25),
                            check_size=Mock(), s3_client=Mock(return_value=client),
                            mapper=Mock(return_value=(2, 1, 1, Counter({"go | sql": 1}))),
                            read_header=Mock(return_value=[])), patch.dict(os.environ, {"JOB_COMPLETION_INDEX":"2"}):
            worker.map_part(SimpleNamespace(run_id="test"))
        call = client.put_object.call_args.kwargs
        self.assertEqual(call["Key"], "lab5/test/parts/002.json")
        part = json.loads(call["Body"])
        self.assertEqual((part["index"], part["start"], part["end"]), (2, 20, 25))
        self.assertEqual(part["pairs"], {"go | sql": 1})

    def test_reducer_combines_parts(self):
        def body(index, start, end, count):
            return {"Body": io.BytesIO(json.dumps(
                dict(index=index, size=15, start=start, end=end,
                     records=2, variant=1, with_skills=1, pairs={"go | sql":count})
            ).encode())}

        client = Mock()
        client.get_object.side_effect = [body(0, 0, 10, 1), body(1, 10, 15, 2)]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pairs.csv"
            with patch.multiple(worker, CHUNK=10, get_size=Mock(return_value=15),
                                check_size=Mock(), s3_client=Mock(return_value=client),
                                check_counts=Mock()) as mocks:
                worker.reduce(SimpleNamespace(run_id="test", out=str(path)))
                worker.check_counts.assert_called_once_with(4, 2, 2)
            self.assertEqual(path.read_text().splitlines(), ["combo,cnt", "go | sql,3"])
            self.assertEqual(client.get_object.call_count, 2)
            client.upload_file.assert_called_once()


if __name__ == "__main__":
    unittest.main()
