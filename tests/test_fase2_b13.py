import threading
import unittest
from unittest import mock

import launcher_web


class PollLoopTests(unittest.TestCase):
    def test_foreground_failure_does_not_block_log_polling(self):
        api = launcher_web.Api.__new__(launcher_web.Api)
        api._poll_stop = threading.Event()
        api._mini_hotkey_event = threading.Event()
        api.process = None
        api._read_new_output = mock.Mock()
        api._emit_log = mock.Mock()

        def fail_foreground():
            api._poll_stop.set()
            raise OSError("errore fittizio")

        with mock.patch.object(launcher_web.screen_context, "poll_foreground",
                               side_effect=fail_foreground):
            api._poll_loop()
        api._read_new_output.assert_called_once()
        api._emit_log.assert_called_once()
