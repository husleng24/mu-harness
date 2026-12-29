import socket
import time
import unittest
from unittest.mock import Mock

import cli_stream
import pi_bridge as bridge

INSTALL = b'{"type":"installed"}'


class Bridge(unittest.TestCase):
    def setUp(self):
        left, right = socket.socketpair()
        self.server, self.client = self.enterContext(left), self.enterContext(right)
        self.client.settimeout(1)
        self.session = Mock()
        self.service = bridge.Bridge(left, self.session, time.monotonic_ns()+1_000_000_000)

    def message(self, data):
        self.client.sendall(cli_stream.COUNT.pack(len(data))+data)

    def install(self):
        self.message(INSTALL)
        self.service.handle()
        self.assertEqual(self.client.recv(128), cli_stream.COUNT.pack(11)+b'{"ok":true}')

    def test_install_and_body_order(self):
        self.install()
        self.service.post(b'body')
        self.session.post.assert_called_once_with(b'body')
        self.message(b'first')
        self.message(b'second')
        self.session.handle.return_value = dict(ok=True)
        self.service.handle()
        self.session.handle.assert_called_once_with(b'first')
        self.service.handle()
        self.session.handle.assert_called_with(b'second')

    def test_no_model_before_installation(self):
        with self.assertRaises(ValueError):
            self.service.post(b'body')
        self.message(INSTALL)
        with self.assertRaises(ValueError):
            self.service.handle()
        self.session.post.assert_not_called()

    def test_missing_payload_stops_without_effect(self):
        self.install()
        self.client.sendall(cli_stream.COUNT.pack(2)+b'x')
        self.client.shutdown(socket.SHUT_WR)
        with self.assertRaises(EOFError):
            self.service.handle()
        self.session.handle.assert_not_called()

    def test_lost_result_stops_without_repeating(self):
        self.install()
        self.session.handle.return_value = dict(ok=True)
        self.message(b'change')
        self.client.close()
        with self.assertRaises(OSError):
            self.service.handle()
        with self.assertRaises(ValueError):
            self.service.handle()
        self.session.handle.assert_called_once_with(b'change')

    def test_deadline_before_call(self):
        self.install()
        self.service.stream.deadline = 0
        with self.assertRaises(TimeoutError):
            self.service.handle()
        self.session.handle.assert_not_called()

    def test_oversized_frame_before_payload(self):
        self.client.sendall(cli_stream.COUNT.pack(cli_stream.CAPACITY+1))
        with self.assertRaises(ValueError):
            self.service.handle()


if __name__ == '__main__':
    unittest.main()
