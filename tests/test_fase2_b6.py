import queue
import unittest
from unittest import mock

import memory_store


class EventWriterTests(unittest.TestCase):
    def test_consumed_events_are_acknowledged_even_on_write_error(self):
        for error in (None, OSError("errore fittizio")):
            with self.subTest(error=error):
                events = queue.Queue()
                events.put({"input": "dato fittizio"})
                original_get = events.get
                reads = 0

                def get_once(**kwargs):
                    nonlocal reads
                    reads += 1
                    if reads > 1:
                        raise StopIteration
                    return original_get(**kwargs)

                with (mock.patch.object(memory_store, "_EVENT_QUEUE", events),
                      mock.patch.object(events, "get", side_effect=get_once),
                      mock.patch.object(memory_store, "_write_event", side_effect=error)):
                    with self.assertRaises(StopIteration):
                        memory_store._event_writer_loop()
                self.assertEqual(events.unfinished_tasks, 0)
