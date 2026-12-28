import contextlib
import io
import unittest
from unittest import mock

import main


class ToolLimitTests(unittest.TestCase):
    def test_repeated_tool_calls_end_the_turn(self):
        requests = []

        def fake_stream(*args, **kwargs):
            requests.append(1)
            if len(requests) > 2:
                raise AssertionError("Il modello è stato richiamato oltre il limite")
            return {"message": {"content": "", "tool_calls": [
                {"function": {"name": "list_dir", "arguments": {"path": "."}}}
            ]}}

        result = mock.Mock(ok=True, tool="list_dir", error_code=None)
        result.to_model_text.return_value = "risultato fittizio"
        audio = mock.Mock()
        with (mock.patch.object(main.config, "MAX_TOOL_CALLS_PER_TURN", 1),
              mock.patch.object(main, "_ollama_chat_stream", side_effect=fake_stream),
              mock.patch.object(main.tools, "dispatch_tool_structured", return_value=result) as dispatch,
              mock.patch.object(main.tools, "schemas_for_command", return_value=[]),
              mock.patch.object(main.memory_store, "profile_summary", return_value=""),
              mock.patch.object(main.error_memory, "prompt_section", return_value=""),
              contextlib.redirect_stdout(io.StringIO())):
            answer, streamed = main._answer("Spiegami la fotosintesi", [], audio)
        self.assertIn("Limite", answer)
        self.assertFalse(streamed)
        self.assertEqual(dispatch.call_count, 1)
        self.assertEqual(len(requests), 2)
