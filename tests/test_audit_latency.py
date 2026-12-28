import unittest
from unittest import mock

import main
from audio_io import AudioEngine


class LatencyAuditTests(unittest.TestCase):
    def test_chat_only_cancel_does_not_initialize_audio(self):
        audio = AudioEngine()
        with mock.patch.object(audio, "_load_audio_stack") as load:
            audio.cancel_speech_stream(wait=False)
        load.assert_not_called()

    def test_history_budget_keeps_complete_pairs(self):
        history = [{"role": role, "content": "x" * 100}
                   for _ in range(4) for role in ("user", "assistant")]
        trimmed = main._budget_history(history, "system", "question", None, 140)
        self.assertLess(len(trimmed), len(history))
        self.assertEqual(len(trimmed) % 2, 0)
        self.assertEqual(trimmed[-2:], history[-2:])
