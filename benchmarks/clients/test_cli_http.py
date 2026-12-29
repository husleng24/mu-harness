"""Native HTTP parser and paired local streams with synthetic requests. No listening socket."""
import io
import socket
import time
import unittest
from unittest.mock import Mock, patch

import cli_http as http
import cli_stream


class Request:
    def __init__(self, raw):
        self.raw = raw
        self.sent = bytearray()

    def settimeout(self, timeout):
        pass

    def makefile(self, mode, *unused):
        if mode != 'rb':
            raise ValueError('unexpected socket mode')
        return io.BytesIO(self.raw)

    def sendall(self, data):
        self.sent.extend(data)


def message(raw):
    return cli_stream.COUNT.pack(len(raw))+raw


class Client(unittest.TestCase):
    def setUp(self):
        left, right = socket.socketpair()
        self.left, self.right = self.enterContext(left), self.enterContext(right)
        self.end = time.monotonic_ns()+2_000_000_000
        self.service = http.Supervisor(self.left, self.end)
        self.stream = cli_stream.Stream(self.right, self.end)

    def post(self, control, body, extra=''):
        packet = (f'POST {control.endpoint} HTTP/1.1\r\nHost: 127.0.0.1\r\n'
                  f'Content-Length: {len(body)}\r\n{extra}\r\n').encode()+body
        request = Request(packet)
        http.Handler(request, ('127.0.0.1', 19000), Mock(control=control, channel=()))
        return bytes(request.sent)

    def test_unavailable_guest_never_listens(self):
        with patch.object(http.sys, 'platform', 'other'), patch.object(http, '_Server') as listener:
            with self.assertRaises(ValueError):
                http.serve('pi', self.right.fileno(), self.end, 2)
        listener.assert_not_called()

    def test_two_rounds_and_budget_via_guest_handler(self):
        for name in ('pi', 'codex'):
            endpoint = http.Control(name, self.stream, 2)
            for n in (1, 2):
                body = b'{"feedback":%d}' % n
                reply = b'data: %d\n\n' % n
                self.left.sendall(message(reply))
                result = self.post(endpoint, body)
                self.assertEqual(self.left.recv(128), message(body))
                self.assertIn(b'200 OK', result)
                self.assertIn(b'text/event-stream', result)
                self.assertTrue(result.endswith(reply))
            self.assertIn(b'400 dispatch budget', self.post(endpoint, b'{}'))
            self.assertEqual(endpoint.count, 2)
            self.assertTrue(endpoint.blocked)
            with self.assertRaises(ValueError):
                endpoint.exchange(b'{}')

    def test_body_to_callback_unchanged_and_close_checked(self):
        session = Mock()
        session.post.return_value = b'sse'
        self.stream.send(b'18001')
        self.assertEqual(self.service.start(), 'http://127.0.0.1:18001')
        for n in (1, 2):
            self.stream.send(b'in-%d' % n)
            self.service.handle(session)
            session.post.assert_called_with(b'in-%d' % n)
            self.assertEqual(self.stream.receive(), b'sse')
        self.stream.send(b'{"blocked":false,"count":2}')
        self.assertFalse(self.service.close())
        self.assertEqual(session.post.call_count, 2)
        with self.assertRaises(ValueError):
            self.service.handle(session)

    def test_lost_reply_never_reissued(self):
        self.stream.send(b'18001')
        self.service.start()
        self.stream.send(b'input')
        self.right.close()
        session = Mock()
        session.post.return_value = b'terminal'
        with self.assertRaises(OSError):
            self.service.handle(session)
        with self.assertRaises(ValueError):
            self.service.handle(session)
        session.post.assert_called_once()

    def test_incomplete_driver_response_latches_failure(self):
        endpoint = http.Control('pi', self.stream, 2)
        self.left.sendall(cli_stream.COUNT.pack(8)+b'x')
        self.left.shutdown(socket.SHUT_WR)
        with self.assertRaises(EOFError):
            endpoint.exchange(b'input')
        with self.assertRaises(ValueError):
            endpoint.exchange(b'input')
        self.assertEqual(endpoint.count, 0)

    def test_payload_framing_ambiguity(self):
        for extra in ('Content-Length: 5\r\n', 'Transfer-Encoding: chunked\r\n', 'Content-Encoding: gzip\r\n'):
            endpoint = http.Control('codex', self.stream, 2)
            with self.assertRaises(ValueError):
                self.post(endpoint, b'input', extra)
            self.assertEqual(endpoint.count, 0)


if __name__ == '__main__':
    unittest.main()
