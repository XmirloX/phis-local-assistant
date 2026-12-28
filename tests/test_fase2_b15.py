import unittest
from unittest import mock

from audio_io import AudioEngine


class ChatOnlyAudioTests(unittest.TestCase):
    def test_locked_capture_does_not_initialize_audio_or_open_device(self):
        audio = AudioEngine()
        audio.lock_microphone()
        audio._stop.set()
        with mock.patch.object(audio, "_load_audio_stack") as load:
            audio._capture_loop()
        load.assert_not_called()

    def test_start_in_chat_mode_does_not_wait_for_microphone(self):
        audio = AudioEngine()
        audio.lock_microphone()
        with (mock.patch.object(audio, "_load_audio_stack"),
              mock.patch("audio_io.threading.Thread"),
              mock.patch.object(audio._startup_ready, "wait") as wait):
            audio.start()
        wait.assert_not_called()
