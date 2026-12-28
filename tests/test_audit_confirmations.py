import queue
import unittest
from unittest import mock

import main
from audio_io import AudioEngine


class ConfirmationAuditTests(unittest.TestCase):
    def test_typed_screen_is_never_confirmation(self):
        self.assertEqual(main._confirmation_text("typed", ("ciao", "sì")), "ciao")

    def test_unrelated_events_are_preserved(self):
        audio = AudioEngine()
        audio.events.put(("typed", ("nuova richiesta", None)))
        audio.events.put(("typed", ("sì", None)))
        with mock.patch.object(main.config, "CONFIRMATION_TIMEOUT_SECONDS", 0.1):
            self.assertTrue(main._wait_confirmation(audio, {"si"}, {"no"}))
        self.assertEqual(audio.get_event(timeout=0), ("typed", ("nuova richiesta", None)))
        with self.assertRaises(queue.Empty):
            audio.get_event(timeout=0)

    def test_confirmation_requires_exact_phrase(self):
        audio = AudioEngine()
        audio.events.put(("typed", ("non confermo azione critica", None)))
        with mock.patch.object(main.config, "CONFIRMATION_TIMEOUT_SECONDS", 0.01):
            self.assertFalse(main._wait_confirmation(audio, {"confermo azione critica"}, {"no"}))
