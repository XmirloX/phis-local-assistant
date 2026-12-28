"""Test del contratto errori dei tool e dei marker di stato PHIS_STATUS."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import tools  # noqa: E402


class TestToolErrorContract(unittest.TestCase):
    def test_tool_error_defaults(self):
        err = tools.ToolError("qualcosa è fallito")
        self.assertEqual(err.code, "TOOL_ERROR")
        self.assertFalse(err.retryable)
        err2 = tools.ToolError("timeout", code="TIMEOUT", retryable=True)
        self.assertEqual(err2.code, "TIMEOUT")
        self.assertTrue(err2.retryable)

    def test_error_code_mapping(self):
        self.assertEqual(
            tools._error_code(tools.ToolError("Strumento non disponibile.")),
            "UNKNOWN_TOOL")
        self.assertEqual(
            tools._error_code(tools.ToolError("Il percorso non è un file.")),
            "FILE_NOT_FOUND")
        self.assertEqual(
            tools._error_code(tools.ToolError("Il percorso non è un file esistente.")),
            "FILE_NOT_FOUND")
        self.assertEqual(
            tools._error_code(tools.ToolError("Il percorso non è una cartella.")),
            "FILE_NOT_FOUND")
        self.assertEqual(
            tools._error_code(tools.ToolError("Percorso fuori dalle cartelle consentite.")),
            "PERMISSION_DENIED")
        self.assertEqual(
            tools._error_code(tools.ToolError("Sessione Windows non autorizzata.")),
            "PERMISSION_DENIED")
        self.assertEqual(
            tools._error_code(ValueError("argomenti non validi")), "INVALID_PARAMS")
        self.assertEqual(tools._error_code(RuntimeError("boh")), "TOOL_ERROR")
        # codice esplicito ha la precedenza sulla mappatura
        self.assertEqual(
            tools._error_code(tools.ToolError("x", code="CUSTOM")), "CUSTOM")


class TestDispatchToolStructured(unittest.TestCase):
    def _confirm_yes(self, level, preview):
        return True

    def test_unknown_tool_returns_error_envelope(self):
        result = tools.dispatch_tool_structured(
            "tool_inesistente", {}, self._confirm_yes)
        self.assertEqual(result.status, "error")
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "UNKNOWN_TOOL")
        self.assertEqual(result.tool, "tool_inesistente")
        self.assertIn("Errore UNKNOWN_TOOL", result.to_model_text())

    def test_tool_error_does_not_raise(self):
        # read_text_file su percorso inesistente -> FILE_NOT_FOUND, niente crash
        result = tools.dispatch_tool_structured(
            "read_text_file",
            {"path": "C:\\definitely\\not\\here\\file_xyz_123.txt"},
            self._confirm_yes)
        self.assertEqual(result.status, "error")
        self.assertIn(result.error_code, {"FILE_NOT_FOUND", "PERMISSION_DENIED"})
        self.assertIsNotNone(result.details)

    def test_ok_result_shape(self):
        result = tools.dispatch_tool_structured(
            "read_clipboard", {}, self._confirm_yes)
        self.assertEqual(result.status, "ok")
        self.assertTrue(result.ok)
        self.assertIsNotNone(result.data)
        self.assertIsNone(result.error_code)

    def test_handler_exception_becomes_internal(self, ):
        # Forza un handler che solleva un'eccezione non ToolError
        original = tools._HANDLERS.get("read_clipboard")

        def _boom():
            raise RuntimeError("esplosione simulata")

        tools._HANDLERS["read_clipboard"] = _boom
        try:
            result = tools.dispatch_tool_structured(
                "read_clipboard", {}, self._confirm_yes)
        finally:
            tools._HANDLERS["read_clipboard"] = original
        self.assertEqual(result.status, "error")
        self.assertEqual(result.error_code, "INTERNAL")
        self.assertIn("RuntimeError", result.details or "")
        self.assertFalse(result.retryable)

    def test_retryable_hint_in_model_text(self):
        result = tools.ToolResult(
            status="error", error_code="TIMEOUT", details="attesa scaduta",
            retryable=True, tool="open_url")
        text = result.to_model_text()
        self.assertIn("TIMEOUT", text)
        self.assertIn("riprovare", text)


class TestStatusMarkers(unittest.TestCase):
    """I marker PHIS_STATUS annunciati verso la GUI esistono nel codice."""

    def test_status_map_covers_pipeline_states(self):
        import launcher_web
        for key in ("ROUTING", "SYNTHESIZING", "EXECUTING", "TURN_ERROR"):
            self.assertIn(key, launcher_web.Api._STATUS_MAP)

    def test_main_emits_pipeline_markers(self):
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        for marker in ("PHIS_STATUS:ROUTING", "PHIS_STATUS:SYNTHESIZING",
                       "PHIS_STATUS:TURN_ERROR", "PHIS_STATUS:EXECUTING"):
            self.assertIn(marker, source)


class TestToolSchemasSelection(unittest.TestCase):
    """Classifier/bundle/schema selezione in tools.py."""

    def setUp(self):
        import config
        self._saved = dict(config.USER_SETTINGS)

    def tearDown(self):
        import config
        config.USER_SETTINGS.clear()
        config.USER_SETTINGS.update(self._saved)

    def test_needs_tools_smalltalk_false(self):
        for cmd in ("ciao", "come stai", "che ore sono", "perché il cielo è azzurro",
                    "traduci 'hello' in italiano", "cosa puoi fare"):
            self.assertFalse(tools.needs_tools(cmd), cmd)

    def test_needs_tools_commands_true(self):
        for cmd in ("apri spotify", "leggi il file x.txt", "che finestre ho aperte",
                    "cerca il meteo", "blocca il pc", "vorrei che tu mi aprissi chrome"):
            self.assertTrue(tools.needs_tools(cmd), cmd)

    def test_needs_tools_doubt_defaults_true(self):
        self.assertTrue(tools.needs_tools("non so bene cosa fare adesso"))

    def test_schemas_for_command_classifier_mode(self):
        import config
        config.USER_SETTINGS["tools_mode"] = "classifier"
        self.assertIsNone(tools.schemas_for_command("ciao come stai"))
        self.assertEqual(len(tools.schemas_for_command("apri spotify")),
                         len(tools.TOOL_SCHEMAS))

    def test_schemas_for_command_bundles_mode(self):
        import config
        config.USER_SETTINGS["tools_mode"] = "bundles"
        web = tools.schemas_for_command("cerca su google i gatti")
        self.assertEqual([s["function"]["name"] for s in web], ["open_url"])
        files = tools.schemas_for_command("leggi il file note.txt")
        names = [s["function"]["name"] for s in files]
        self.assertIn("read_text_file", names)
        self.assertNotIn("open_url", names)
        self.assertIsNone(tools.schemas_for_command("che ore sono"))

    def test_schemas_for_command_off_mode(self):
        import config
        config.USER_SETTINGS["tools_mode"] = "off"
        self.assertIsNone(tools.schemas_for_command("apri spotify"))

    def test_tools_mode_override_per_model(self):
        import config
        config.USER_SETTINGS["tools_mode"] = "classifier"
        config.USER_SETTINGS["tools_mode_overrides"] = {"llama3.2": "off"}
        config.USER_SETTINGS["ollama_model"] = "llama3.2:latest"
        self.assertEqual(config.current_tools_mode(), "off")


if __name__ == "__main__":
    unittest.main(verbosity=2)
