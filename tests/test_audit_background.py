import tempfile
import unittest
from pathlib import Path
from unittest import mock

import main
import tuning


class BackgroundAuditTests(unittest.TestCase):
    def test_interactive_turn_prevents_background_chat(self):
        main._INTERACTIVE_ACTIVE.set()
        try:
            with mock.patch.object(main, "_ollama_chat_once") as call:
                with self.assertRaises(InterruptedError):
                    main._ollama_chat([])
                call.assert_not_called()
        finally:
            main._INTERACTIVE_ACTIVE.clear()

    def test_empty_golden_suite_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(tuning, "GOLDEN_DIR", Path(directory)):
                self.assertFalse(tuning.run_golden_suite(lambda _: {})["ok"])

    def test_interrupted_golden_does_not_run_remaining_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "cases.jsonl").write_text(
                '{"input":"uno","expect":"uno"}\n{"input":"due","expect":"due"}\n',
                encoding="utf-8")
            call = mock.Mock(side_effect=InterruptedError())
            with mock.patch.object(tuning, "GOLDEN_DIR", Path(directory)):
                result = tuning.run_golden_suite(call)
            self.assertTrue(result["interrupted"])
            self.assertEqual(call.call_count, 1)
