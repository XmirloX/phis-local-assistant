import json
import queue
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import config
import launcher_web
import main
import turn_control


class FakeAudio:
    def __init__(self):
        self.restored = []
        self.cancelled = False

    def get_event(self, timeout=0):
        raise queue.Empty

    def restore_events(self, events):
        self.restored.extend(events)

    def cancel_speech_stream(self, wait=False):
        self.cancelled = True


class TurnControlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.addCleanup(main._TURN_CANCEL.clear)
        main._TURN_CANCEL.clear()

    def test_tokens_are_scoped_and_paths_validated(self):
        token, other = turn_control.new_id(), turn_control.new_id()
        turn_control.write_control(self.directory, token, {"approved": True})
        self.assertIsNone(turn_control.take_control(self.directory, other))
        self.assertEqual(turn_control.take_control(self.directory, token), {"approved": True})
        self.assertIsNone(turn_control.take_control(self.directory, token))
        for invalid in ("../escape", "a" * 31, "A" * 32, ""):
            with self.assertRaises(ValueError):
                turn_control.control_path(self.directory, invalid)
        self.assertFalse(list(self.directory.glob("*.tmp")))

    def test_confirmation_only_accepts_current_challenge(self):
        api = launcher_web.Api.__new__(launcher_web.Api)
        api._control_lock = threading.RLock()
        token = turn_control.new_id()
        api._confirmation = {"id": token}
        with patch.object(config, "CONFIRM_REPLY_DIR", self.directory):
            self.assertFalse(api.confirm_action(turn_control.new_id(), True))
            self.assertFalse(api.confirm_action(token, "true"))
            self.assertTrue(api.confirm_action(token, True))
            self.assertFalse(api.confirm_action(token, True))
            self.assertEqual(turn_control.take_control(self.directory, token), {"approved": True})

    def test_cancel_only_current_turn_and_stops_audio(self):
        api = launcher_web.Api.__new__(launcher_web.Api)
        api._control_lock = threading.RLock()
        api._turn_id = turn_control.new_id()
        audio = FakeAudio()
        with patch.object(config, "TURN_CANCEL_DIR", self.directory):
            self.assertFalse(api.cancel_turn(turn_control.new_id()))
            self.assertTrue(api.cancel_turn(api._turn_id))
            main._watch_turn(api._turn_id, audio, threading.Event())
        self.assertTrue(main._TURN_CANCEL.is_set())
        self.assertTrue(audio.cancelled)

    def test_confirmation_reply_and_cancel_are_checked(self):
        token = turn_control.new_id()
        audio = FakeAudio()
        with patch.object(config, "CONFIRM_REPLY_DIR", self.directory):
            turn_control.write_control(self.directory, token, {"approved": True})
            self.assertTrue(main._wait_confirmation(audio, {"si"}, {"no"}, challenge=token))
            turn_control.write_control(self.directory, token, {"approved": True})
            main._TURN_CANCEL.set()
            self.assertFalse(main._wait_confirmation(audio, {"si"}, {"no"}, challenge=token))
        self.assertEqual(audio.restored, [])

    def test_stream_is_flushed_before_turn_end(self):
        api = launcher_web.Api.__new__(launcher_web.Api)
        api._control_lock = threading.RLock()
        api._delta_buffer = ["Ciao"]
        api._turn_id = "a" * 32
        api._confirmation = None
        api._emit = Mock()
        api._process_chat_line('PHIS_TURN | {"state":"end","id":"' + "a" * 32 + '"}')
        self.assertEqual([call.args[0]["type"] for call in api._emit.call_args_list],
                         ["chat_delta", "turn"])
        self.assertIsNone(api._turn_id)

    def test_old_confirmation_close_cannot_close_new_challenge(self):
        api = launcher_web.Api.__new__(launcher_web.Api)
        api._control_lock = threading.RLock()
        api._delta_buffer = []
        api._confirmation = {"id": "new"}
        api._emit = Mock()
        api._process_chat_line('PHIS_CONFIRM | {"state":"closed","id":"old"}')
        self.assertEqual(api._confirmation["id"], "new")

    def test_mini_geometry_repairs_legacy_closed_height(self):
        api = launcher_web.Api.__new__(launcher_web.Api)
        path = self.directory / "mini-geometry.json"
        with patch.object(launcher_web.Api, "_MINI_GEOMETRY_FILE", path):
            path.write_text(json.dumps({"w": 380, "h": 100, "x": 0, "y": 0}), encoding="utf-8")
            self.assertEqual(api._load_mini_geometry(),
                             {"w": 440, "h": 56, "expanded_h": 260, "x": 0, "y": 0})

    def test_mini_geometry_keeps_expanded_size_separate(self):
        api = launcher_web.Api.__new__(launcher_web.Api)
        api._mini_window = Mock(return_value=Mock(x=0, y=12))
        path = self.directory / "mini-geometry.json"
        with patch.object(launcher_web.Api, "_MINI_GEOMETRY_FILE", path), \
                patch.object(config, "RUNTIME_DIR", self.directory):
            api._save_mini_geometry(540, 56, 410)
            self.assertEqual(api._load_mini_geometry(),
                             {"w": 540, "h": 56, "expanded_h": 410, "x": 0, "y": 12})


if __name__ == "__main__":
    unittest.main()
