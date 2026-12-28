import unittest

import tuning


class GoldenReplyTests(unittest.TestCase):
    def test_keyword_does_not_make_a_tool_call_a_valid_answer(self):
        for message in ({"content": "La memoria RAM", "tool_calls": [{"function": {"name": "x"}}]},
                        {"content": '{"name":"x","arguments":{"text":"RAM"}}'},
                        {"content": '```json\n{"name":"x","arguments":{"text":"RAM"}}\n```'}):
            self.assertFalse(tuning._golden_reply_matches({"message": message}, "RAM"))

    def test_normal_text_matches_without_accents(self):
        self.assertTrue(tuning._golden_reply_matches({"message": {"content": "È una memoria."}}, "e una memoria"))
        self.assertFalse(tuning._golden_reply_matches({"message": {"content": ""}}, "memoria"))


if __name__ == "__main__":
    unittest.main()
