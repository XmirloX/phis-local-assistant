import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config


class SettingsWriteTests(unittest.TestCase):
    def test_saves_merge_latest_disk_values_and_use_unique_temporaries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(json.dumps({"input_gain": 1.7}), encoding="utf-8")
            sources = []
            replace = Path.replace

            def record_replace(source, target):
                sources.append(source)
                return replace(source, target)

            with (mock.patch.object(config, "SETTINGS_PATH", path),
                  mock.patch.object(config, "USER_SETTINGS", dict(config.USER_SETTINGS)),
                  mock.patch.object(Path, "replace", record_replace)):
                config.save_user_settings({"vad_threshold": 0.6})
                config.save_user_settings({"followup_seconds": 60})
                saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["input_gain"], 1.7)
            self.assertEqual(saved["vad_threshold"], 0.6)
            self.assertEqual(saved["followup_seconds"], 60)
            self.assertEqual(len(set(sources)), 2)
