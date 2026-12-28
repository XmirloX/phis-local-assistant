import unittest
from unittest import mock

import launcher_web


class TrayFallbackTests(unittest.TestCase):
    def test_close_without_available_tray_does_not_hide_window(self):
        api = launcher_web.Api.__new__(launcher_web.Api)
        api._quitting = False
        api._tray_icon = None
        api.close_to_tray_enabled = mock.Mock(return_value=True)
        api.hide_main = mock.Mock()
        api.request_close = mock.Mock()
        self.assertTrue(api.on_main_closing())
        api.hide_main.assert_not_called()
        api.request_close.assert_called_once()

    def test_close_with_visible_tray_keeps_background_mode(self):
        api = launcher_web.Api.__new__(launcher_web.Api)
        api._quitting = False
        api._tray_icon = mock.Mock(visible=True)
        api.close_to_tray_enabled = mock.Mock(return_value=True)
        api.hide_main = mock.Mock()
        api.request_close = mock.Mock()
        self.assertFalse(api.on_main_closing())
        api.hide_main.assert_called_once()
        api.request_close.assert_not_called()
