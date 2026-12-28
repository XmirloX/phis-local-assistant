import tempfile
import unittest
from pathlib import Path
from unittest import mock

import main
import memory_store as store


class MemoryAuditTests(unittest.TestCase):
    def test_invalid_extraction_does_not_advance_cursor(self):
        with mock.patch.object(store, "read_events_since", return_value=([{"input": "ciao"}], 42)), \
                mock.patch.object(store, "consolidate", return_value={"valid": False, "candidates": []}):
            self.assertEqual(main._consolidate_memory_once(0, mock.Mock()), 0)

    def test_cursor_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(store, "DATA_DIR", Path(directory)):
            (Path(directory) / "events.jsonl").write_text('{"input":"ciao"}\n', encoding="utf-8")
            store.save_consolidation_cursor(8)
            self.assertEqual(store.load_consolidation_cursor(), 8)

    def test_read_limited_batch(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(store, "DATA_DIR", Path(directory)):
            (Path(directory) / "events.jsonl").write_text('{"a":1}\n{"a":2}\n', encoding="utf-8")
            events, offset = store.read_events_since(0, limit=1)
            self.assertEqual(events, [{"a": 1}])
            self.assertEqual(store.read_events_since(offset)[0], [{"a": 2}])
