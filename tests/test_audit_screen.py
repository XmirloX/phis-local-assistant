import sys
import unittest
from unittest import mock

import screen_context


class ScreenAuditTests(unittest.TestCase):
    def test_nontext_clipboard_is_not_overwritten(self):
        clip = mock.Mock()
        clip.paste.return_value = ""
        with mock.patch.dict(sys.modules, {"pyperclip": clip}), \
                mock.patch.object(screen_context, "_foreground_hwnd", return_value=1), \
                mock.patch.object(screen_context, "_send_ctrl_c") as send:
            self.assertIsNone(screen_context._read_selection(1))
        send.assert_not_called()
        clip.copy.assert_not_called()

    def test_ocr_passes_image_in_memory(self):
        image = mock.Mock(size=(10, 10))
        image.save.side_effect = lambda stream, fmt: stream.write(b"png")
        result = mock.Mock(returncode=0, stdout=b"testo", stderr=b"")
        with mock.patch.object(screen_context.subprocess, "run", return_value=result) as run:
            self.assertEqual(screen_context._ocr_image(image), "testo")
        self.assertIn("-FromStdin", run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs["input"], b"cG5n")

    def test_unfocused_selection_never_restores_clipboard(self):
        clip = mock.Mock()
        clip.paste.return_value = "originale"
        with mock.patch.dict(sys.modules, {"pyperclip": clip}), \
                mock.patch.object(screen_context, "_foreground_hwnd", return_value=1), \
                mock.patch.object(screen_context.config, "SCREEN_STEAL_FOCUS", False):
            self.assertIsNone(screen_context._read_selection(2))
        clip.copy.assert_not_called()

    def test_failed_clipboard_read_does_not_send_copy(self):
        clip = mock.Mock()
        clip.paste.side_effect = RuntimeError()
        with mock.patch.dict(sys.modules, {"pyperclip": clip}), \
                mock.patch.object(screen_context, "_foreground_hwnd", return_value=1), \
                mock.patch.object(screen_context, "_send_ctrl_c") as send:
            self.assertIsNone(screen_context._read_selection(1))
        send.assert_not_called()
        clip.copy.assert_not_called()
