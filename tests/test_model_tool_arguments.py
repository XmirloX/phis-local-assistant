import unittest
from unittest.mock import patch

import main


class ModelToolArgumentTests(unittest.TestCase):
    def test_invalid_arguments_never_dispatch(self):
        for call in ({"function": {"name": "lock_computer", "arguments": "{"}},
                     {"function": {"name": "lock_computer", "arguments": "[]"}},
                     {"function": None}, None):
            with patch.object(main.tools, "dispatch_tool_structured") as dispatch:
                result = main._dispatch_model_call(call, lambda *_: False)
            dispatch.assert_not_called()
            self.assertFalse(result.ok)
            self.assertEqual(result.error_code, "INVALID_ARGS")

    def test_valid_json_object_is_dispatched(self):
        call = {"function": {"name": "open_url", "arguments": '{"target":"example.com"}'}}
        with patch.object(main.tools, "dispatch_tool_structured") as dispatch:
            main._dispatch_model_call(call, lambda *_: False)
        self.assertEqual(dispatch.call_args.args[:2], ("open_url", {"target": "example.com"}))


if __name__ == "__main__":
    unittest.main()
