import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app_actions
import config
import tools


class BypassTests(unittest.TestCase):
    def test_direct_typing_requires_dispatch_authorization(self):
        with (mock.patch.object(tools, "active_window_info", return_value=(1, "Editor", "editor.exe", 2)),
              mock.patch.object(tools, "_send_unicode_text") as send):
            with self.assertRaises(tools.ToolError):
                tools.type_text("test")
        send.assert_not_called()

    def test_model_cannot_supply_internal_confirmation(self):
        handler = mock.Mock()
        with (mock.patch.object(tools, "is_owner_account", return_value=True),
              mock.patch.object(tools, "_resolve_app_request", return_value=(None, [], "", None)),
              mock.patch.dict(tools._HANDLERS, {"open_application": handler})):
            with self.assertRaises(tools.ToolError):
                tools.dispatch_tool("open_application", {"name": "app", "_confirmed": True},
                                    lambda *_: False)
        handler.assert_not_called()

    def test_non_web_url_is_never_opened(self):
        with (mock.patch.object(tools.webbrowser, "open_new_tab") as browser,
              mock.patch.object(tools, "_find_open_page_window", return_value=None)):
            with self.assertRaises(tools.ToolError):
                tools.open_url("file:///example")
        browser.assert_not_called()

    def test_teams_meeting_rejects_non_teams_uri(self):
        with mock.patch.object(app_actions, "_open_uri") as open_uri:
            result = app_actions._act_teams_meeting({"url": "file:///example"})
        self.assertFalse(result["ok"])
        open_uri.assert_not_called()

    def test_vscode_cannot_resolve_outside_allowed_roots(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            allowed = base / "allowed"
            allowed.mkdir()
            outside = base / "outside.txt"
            outside.write_text("test", encoding="utf-8")
            with mock.patch.object(config, "ALLOWED_READ_ROOTS", (allowed,)):
                path, _ = app_actions._resolve_vscode_target(str(outside))
            self.assertIsNone(path)
