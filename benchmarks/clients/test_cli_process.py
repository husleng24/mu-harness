"""Pair the real callback and HTTP supervisor streams without starting a client or project."""
import os
import socket
import threading
import time
import unittest
from unittest.mock import Mock

import cli_http
import cli_process
import cli_stream
import pi_bridge
import pi_session


class Process(unittest.TestCase):
    def setUp(self):
        self.end = time.monotonic_ns()+3_000_000_000
        self.exit, self.finish = os.pipe()
        self.addCleanup(os.close, self.exit)
        self.addCleanup(os.close, self.finish)
        a, b = socket.socketpair()
        c, d = socket.socketpair()
        self.service = cli_http.Supervisor(self.enterContext(a), self.end)
        self.driver = cli_stream.Stream(self.enterContext(b), self.end)
        self.client = cli_stream.Stream(self.enterContext(d), self.end)
        self.console = Mock()
        self.console.post.return_value = b'sse'
        self.session = pi_session.Pi(self.console, Mock())
        self.bridge = pi_bridge.Bridge(self.enterContext(c), self.session, self.end)
        self.driver.send(b'10001')
        self.service.start()

    def pump(self):
        cli_process.pump(self.exit, self.service, self.bridge)

    def test_serial_order_until_clean_exit(self):
        def exchange():
            self.client.send(b'{"type":"installed"}')
            self.client.receive()
            self.driver.send(b'one')
            self.driver.receive()
            self.client.send(b'{"type":"tool_call","toolName":"read","toolCallId":"k","input":{"path":"f"}}')
            self.client.receive()
            self.client.send(b'{"type":"observed","id":"k","error":true,"content":["denied"]}')
            self.client.receive()
            self.driver.send(b'two')
            self.driver.receive()
            self.client.peer.shutdown(socket.SHUT_WR)
            os.write(self.finish, b'x')

        self.console.vote.return_value = b'deny'
        client = threading.Thread(target=exchange)
        client.start()
        try:
            self.pump()
        finally:
            client.join(4)
        self.console.vote.assert_called_once()
        self.console.post.assert_called_with(b'two', {'k': pi_session._digest('denied')})
        self.assertEqual(self.service.count, 2)
        self.assertEqual(self.session.turn, 2)
        self.assertFalse(self.session.observed)

    def test_exit_and_buffered_request_cannot_advance(self):
        self.driver.send(b'one')
        os.write(self.finish, b'x')
        with self.assertRaises(ValueError):
            self.pump()
        self.console.post.assert_not_called()

    def test_separate_channels_cannot_race(self):
        self.client.send(b'{"type":"installed"}')
        self.driver.send(b'first')
        with self.assertRaises(ValueError):
            self.pump()
        self.console.post.assert_not_called()

    def test_closed_callback_stops_later_requests(self):
        self.client.peer.shutdown(socket.SHUT_WR)
        self.driver.send(b'first')
        with self.assertRaises(ValueError):
            self.pump()
        self.console.post.assert_not_called()

    def test_partial_callback_does_not_wait_for_exit(self):
        self.client.peer.sendall(b'\0\0')
        self.client.peer.shutdown(socket.SHUT_WR)
        with self.assertRaises(EOFError):
            self.pump()

    def test_expiry_before_input(self):
        self.service.stream.deadline = 0
        with self.assertRaises(TimeoutError):
            self.pump()

    def test_unavailable_guest_cannot_launch(self):
        with self.assertRaises(ValueError):
            with cli_process.child(['missing'], 1001, {}, ()):
                self.fail('unexpected child')


if __name__ == '__main__':
    unittest.main()
