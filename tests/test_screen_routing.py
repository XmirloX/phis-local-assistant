import contextlib
import threading
import unittest
from unittest import mock

from PIL import Image

import screen_context as sc


class ScreenRoutingTests(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (20, 20), "white")
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        patch = self.stack.enter_context
        patch(mock.patch.object(sc.os, "name", "nt"))
        patch(mock.patch.object(sc, "_user32", object()))
        patch(mock.patch.object(sc, "_pick_target", return_value=(42, "test")))
        patch(mock.patch.object(sc, "_window_info", return_value={"title": "Test", "process": "test"}))
        patch(mock.patch.object(sc, "_capture_target_image", return_value=(self.image, None)))
        self.selection = patch(mock.patch.object(sc, "_read_selection", return_value=None))
        self.ocr = patch(mock.patch.object(sc, "_ocr_image", return_value="Testo leggibile"))
        self.vision = patch(mock.patch.object(sc, "vision_describe", return_value={
            "ok": True, "text": "Un grafico", "ms": 10, "model": "test"}))

    def test_auto_visual_uses_vision_first(self):
        result = sc.capture_screen_context("Cosa vedi nel grafico?", keep_image=True)
        self.assertEqual(result["source"], "vision")
        self.assertIs(result["_image"], self.image)
        self.vision.assert_called_once_with(self.image, "Cosa vedi nel grafico?")
        self.ocr.assert_not_called()
        self.selection.assert_not_called()

    def test_explicit_text_uses_ocr(self):
        result = sc.capture_screen_context("Trascrivi il testo")
        self.assertEqual(result["source"], "ocr")
        self.ocr.assert_called_once_with(self.image)

    def test_forced_vision_never_falls_back_to_ocr(self):
        self.vision.return_value = {"ok": False, "error": "non disponibile", "ms": 1}
        result = sc.capture_screen_context("Leggi", mode="vision")
        self.assertFalse(result["ok"])
        self.ocr.assert_not_called()

    def test_auto_fallback_is_labelled(self):
        self.vision.return_value = {"ok": False, "error": "non disponibile", "ms": 1}
        result = sc.capture_screen_context("Cosa vedi?")
        self.assertEqual(result["source"], "ocr")
        self.assertIn("non disponibile", result["warning"])
        self.assertIn("Fonte: OCR", sc.format_screen_context(result))

    def test_invalid_selected_window_never_uses_another(self):
        with mock.patch.object(sc, "_iter_visible_windows", return_value=[(42, "Test", "test")]):
            result = sc.capture_screen_context(target_hwnd=99)
        self.assertFalse(result["ok"])
        self.vision.assert_not_called()

    def test_prompt_and_preview(self):
        self.assertIn("grafico", sc._vision_prompt(False, "Descrivi il grafico"))
        self.assertFalse(sc._prefers_text("Copia questo grafico"))
        self.assertTrue(sc.image_thumbnail(self.image).startswith("data:image/jpeg;base64,"))
        self.assertIsNone(sc.image_thumbnail(None))

    def test_preview_requires_confirmation_and_rejects_stale_token(self):
        from launcher_web import Api

        api = Api.__new__(Api)
        api._screen_lock = threading.RLock()
        api._screen_busy = False
        api._screen_generation = 0
        api._screen_preview = api._pending_screen = None
        api._emit = mock.Mock()
        api._set_screen_share = mock.Mock()
        result = {"ok": True, "source": "vision", "text": "Un grafico",
                  "window_title": "Test", "_image": self.image}
        with mock.patch.object(sc, "capture_screen_context", return_value=result), \
                mock.patch("launcher_web.threading.Thread") as thread:
            thread.return_value.start.side_effect = lambda: thread.call_args.kwargs["target"]()
            api.capture_screen("Cosa vedi?", 42, "vision", True)
        self.assertIsNone(api._pending_screen)
        token = api._screen_preview["id"]
        self.assertFalse(api.attach_screen_preview("scaduto"))
        self.assertTrue(api.attach_screen_preview(token))
        self.assertIn("Fonte: descrizione Vision", api._pending_screen["model_text"])
        self.assertFalse(api.attach_screen_preview(token))
