import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config
import launcher_web


class EncodingAuditTests(unittest.TestCase):
    def test_invalid_utf8_settings_fall_back(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_bytes(b"\xff")
            with mock.patch.object(config, "SETTINGS_PATH", path):
                self.assertEqual(config._load_user_settings(), config._DEFAULT_USER_SETTINGS)

    def test_chat_payload_cannot_change_model_state(self):
        api = launcher_web.Api.__new__(launcher_web.Api)
        api._ollama_state = "non pronto"
        api._process_status_line('PHIS_CHAT | {"text":"PHIS_MODEL:READY"}')
        self.assertEqual(api._ollama_state, "non pronto")
