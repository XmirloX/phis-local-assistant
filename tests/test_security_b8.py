import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app_actions
import tools


class BatchLaunchTests(unittest.TestCase):
    def test_batch_is_rejected_even_without_arguments(self):
        for executable in ("code.cmd", "launcher.BAT"):
            with self.subTest(executable=executable), mock.patch.object(app_actions.subprocess, "Popen") as run:
                with self.assertRaises(ValueError):
                    app_actions._popen_cli(executable, [])
                run.assert_not_called()

    def test_shortcut_to_batch_is_not_started(self):
        with tempfile.TemporaryDirectory() as directory:
            shortcut = Path(directory) / "app.lnk"
            shortcut.write_bytes(r"C:\demo\launcher.cmd".encode("utf-16-le"))
            with mock.patch.object(tools.os, "startfile") as start:
                ok, _ = tools._launch_resolution(
                    {"kind": "lnk", "target": str(shortcut), "label": "App"})
            self.assertFalse(ok)
            start.assert_not_called()

    def test_explicit_executable_still_uses_argument_list(self):
        with mock.patch.object(app_actions.subprocess, "Popen") as run:
            app_actions._popen_cli("app.exe", ["documento.txt"])
        run.assert_called_once_with(["app.exe", "documento.txt"], shell=False)
