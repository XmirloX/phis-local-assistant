import socket
import threading
import unittest
from unittest import mock

import main


class PendingStreamTests(unittest.TestCase):
    def test_handler_registers_connection_before_opening(self):
        holder = {}
        handler = main._TrackedHTTPHandler(holder, threading.Lock())

        def fake_open(factory, request):
            connection = factory("localhost:11434", timeout=1)
            self.assertIs(holder["connection"], connection)
            return "response fittizia"

        with (mock.patch.object(main.http.client, "HTTPConnection") as connection,
              mock.patch.object(handler, "do_open", side_effect=fake_open)):
            self.assertEqual(handler.http_open(object()), "response fittizia")
        connection.assert_called_once_with("localhost:11434", timeout=1)

    def test_interrupt_before_headers_shuts_down_socket(self):
        connection = mock.Mock()
        holder = {"connection": connection}
        self.assertTrue(main._interrupt_pending_stream(holder, threading.Lock()))
        connection.sock.shutdown.assert_called_once_with(socket.SHUT_RDWR)

    def test_no_socket_yet_can_be_retried(self):
        self.assertFalse(main._interrupt_pending_stream({}, threading.Lock()))

    def test_response_is_closed_after_headers(self):
        response = mock.Mock()
        with mock.patch.object(main, "_close_stream_response") as close:
            self.assertTrue(main._interrupt_pending_stream(
                {"response": response}, threading.Lock()))
        close.assert_called_once_with(response)
