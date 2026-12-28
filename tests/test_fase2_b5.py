import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config
import tuning


class ContextPersistenceTests(unittest.TestCase):
    def test_tuned_context_survives_reload(self):
        names = ("USER_SETTINGS", "OLLAMA_CONTEXT", "OLLAMA_MODEL_NAME",
                 "OLLAMA_MAX_TOKENS", "OLLAMA_KEEP_ALIVE", "VAD_THRESHOLD",
                 "VAD_SILENCE_SECONDS", "INPUT_AUDIO_DEVICE", "INPUT_GAIN",
                 "WHISPER_MODEL", "WHISPER_BEAM_SIZE", "FOLLOWUP_SECONDS")
        original = {name: getattr(config, name) for name in names}
        with (tempfile.TemporaryDirectory() as directory,
              mock.patch.object(config, "SETTINGS_PATH", Path(directory) / "settings.json"),
              mock.patch.multiple(config, **original)):
            ok, _ = tuning.apply_value("ollama_num_ctx", 4096)
            self.assertTrue(ok)
            self.assertEqual(config._load_user_settings()["ollama_num_ctx"], 4096)
            config.OLLAMA_CONTEXT = 8192
            config.refresh_user_settings()
            self.assertEqual(config.OLLAMA_CONTEXT, 4096)

    def test_invalid_context_falls_back_to_default(self):
        for value in (True, "4096", -1, 99999):
            with self.subTest(value=value):
                self.assertEqual(config._validated_settings({"ollama_num_ctx": value})[
                    "ollama_num_ctx"], 8192)
