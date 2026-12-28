import contextlib
import io
import unittest
from unittest import mock

import main


class ToolTextStreamingTests(unittest.TestCase):
    def test_ordinary_braced_text_is_released_at_completion(self):
        def fake_stream(messages, **kwargs):
            kwargs["on_content"]("Esempio ")
            kwargs["on_content"]('{"valore": 1}')
            return {"message": {"content": 'Esempio {"valore": 1}'}}

        with (mock.patch.object(main, "_ollama_chat_stream", side_effect=fake_stream),
              mock.patch.object(main.tools, "schemas_for_command", return_value=[]),
              mock.patch.object(main.memory_store, "profile_summary", return_value=""),
              mock.patch.object(main.error_memory, "prompt_section", return_value=""),
              mock.patch.object(main, "_emit_chat_delta") as emit,
              contextlib.redirect_stdout(io.StringIO())):
            answer, _ = main._answer("Spiegami la fotosintesi", [], mock.Mock())
        self.assertEqual("".join(call.args[0] for call in emit.call_args_list), answer)

    def test_fragmented_tool_json_is_not_published_or_spoken(self):
        def fake_stream(messages, **kwargs):
            for delta in ('`', '`', '`json\n', '{"na', 'me":"list_dir",',
                          '"arguments":{"path":"."}}', '\n```'):
                kwargs["on_content"](delta)
            return {"message": {"content":
                '```json\n{"name":"list_dir","arguments":{"path":"."}}\n```'}}

        result = mock.Mock(ok=True, tool="list_dir", error_code=None)
        result.to_model_text.return_value = "risultato fittizio"
        audio = mock.Mock()
        with (mock.patch.object(main, "_ollama_chat_stream", side_effect=fake_stream),
              mock.patch.object(main.tools, "dispatch_tool_structured", return_value=result),
              mock.patch.object(main.tools, "schemas_for_command", return_value=[]),
              mock.patch.object(main.memory_store, "profile_summary", return_value=""),
              mock.patch.object(main.error_memory, "prompt_section", return_value=""),
              mock.patch.object(main, "_emit_chat_delta") as emit,
              contextlib.redirect_stdout(io.StringIO())):
            # La seconda risposta è testo normale, senza accessi al sistema.
            original = fake_stream
            calls = 0

            def stream(*args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 1:
                    return original(*args, **kwargs)
                kwargs["on_content"]("Fatto.")
                return {"message": {"content": "Fatto."}}

            main._ollama_chat_stream.side_effect = stream
            main._answer("Spiegami la fotosintesi", [], audio)
        published = "".join(call.args[0] for call in emit.call_args_list)
        self.assertEqual(published, "Fatto.")
        self.assertNotIn("list_dir", str(audio.queue_speech_sentence.call_args_list))
