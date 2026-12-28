import queue
import threading
import unittest
from unittest.mock import patch

from audio_io import AudioEngine


class SpeechRecoveryTests(unittest.TestCase):
    def test_worker_releases_waiters_if_audio_stack_fails(self):
        audio = AudioEngine()
        audio._speech_done.clear()
        audio._muted.set()
        with patch.object(audio, "_load_audio_stack", side_effect=RuntimeError("fake failure")):
            audio._speech_worker(queue.Queue(), threading.Event())
        self.assertTrue(audio._speech_done.is_set())
        self.assertFalse(audio._muted.is_set())
        self.assertEqual(audio.events.get_nowait()[0], "error")

    def test_finish_can_be_interrupted_without_releasing_live_worker(self):
        audio = AudioEngine()
        audio._speech_queue = queue.Queue()
        audio._speech_done.clear()
        audio._muted.set()
        audio._stop.set()
        with self.assertRaises(InterruptedError):
            audio.finish_speech_stream()
        self.assertTrue(audio._muted.is_set())


if __name__ == "__main__":
    unittest.main()
