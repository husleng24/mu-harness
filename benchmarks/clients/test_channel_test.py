"""No external service. Exercise only the fixed HTTPS payload and identity checks."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import channel_test as control


class FixedEndpoint(unittest.TestCase):
    def test_authenticated_roundtrip_and_wrong_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            client, server = folder/'client', folder/'server'
            client.mkdir(mode=0o700)
            server.mkdir(mode=0o700)
            pin = control.identity(client)
            control.identity(server)
            cert = control.private(server)[0].read_text()
            info = dict(host='valid-address.trycloudflare.com', run='1234', certificate=cert)
            for host in ['other.example', 'a.trycloudflare.com.other', 'a.trycloudflare.com/x',
                         '.trycloudflare.com', 'a:443.trycloudflare.com', '@a.trycloudflare.com']:
                with self.assertRaises(ValueError):
                    control.validate_ready(dict(info, host=host), '1234')
            control.publish(client/'ready.json', info)
            peer = control.Peer(*control.private(server), control.private(client)[0].read_bytes(), '1234', server=True)

            def post(host, raw):
                self.assertEqual(host, info['host'])
                self.assertNotIn(b'PRIVATE KEY', raw)
                with self.assertRaises(ValueError):
                    control.unpack(raw, '0'*64)
                _, data = control.unpack(raw, pin)
                return peer.step(data)

            with patch.object(control, 'post', side_effect=post) as send:
                with self.assertRaises(ValueError):
                    control.client(client, '4321')
                send.assert_not_called()
                self.assertEqual(control.client(client, '1234'), peer.receipt())
                self.assertEqual(send.call_count, 3)

    def test_setup_errors_never_return_untrusted_details(self):
        for text, category in (("status code 429", "throttled"), ("x509", "certificate"),
                               ("timeout", "timeout"), ("unexpected", "closed")):
            self.assertEqual(control.endpoint_stop(text+" https://private.trycloudflare.com"), category)

    @patch.object(control.http.client, 'HTTPSConnection')
    @patch.object(control.urllib.request, 'proxy_bypass', return_value=False)
    @patch.object(control.urllib.request, 'getproxies', return_value={'https': 'http://127.0.0.1:9999'})
    def test_fixed_https_destination_uses_the_existing_local_system_proxy(self, settings, bypass, connection):
        context = control.ssl.SSLContext(control.ssl.PROTOCOL_TLS_CLIENT)
        address = 'one.trycloudflare.com'
        result = control.connection(address, context)
        bypass.assert_called_once_with(address)
        connection.assert_called_once_with('127.0.0.1', 9999, timeout=15, context=context)
        result.set_tunnel.assert_called_once_with(address, 443)
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, control.ssl.CERT_REQUIRED)
        for bad in ('http://user:pass@127.0.0.1:80', 'http://remote.invalid:3128', 'http://localhost:80/unexpected',
                    'socks5://127.0.0.1:8888', ''):
            settings.return_value = {'https': bad}
            with self.assertRaises(ValueError):
                control.connection(address, context)
        self.assertEqual(connection.call_count, 1)

    @patch.object(control.urllib.request, 'getproxies', return_value={})
    def test_where_timeout_occurs_is_visible_without_peer_data(self, settings):
        for step, labels in [
            ('connect', ['client_connecting', 'client_tls_timeout']),
            ('request', ['client_connecting', 'client_connected']),
            ('getresponse', ['client_connecting', 'client_connected', 'client_sent']),
        ]:
            conn = Mock()
            getattr(conn, step).side_effect = TimeoutError('handshake private error')
            with self.subTest(step=step), patch.object(control, 'phase') as phases, \
                    patch.object(control.http.client, 'HTTPSConnection', return_value=conn), \
                    self.assertRaises(TimeoutError):
                control.post('test.invalid', b'synthetic only')
            conn.close.assert_called_once()
            self.assertEqual(phases.call_args_list, [call(x) for x in labels+['client_http_closed']])

    def test_only_empty_outer_handshakes_can_be_reopened(self):
        for where in ('connect', 'request', 'getresponse'):
            lost, next_conn = Mock(), Mock()
            getattr(lost, where).side_effect = control.ssl.SSLEOFError('early EOF')
            next_conn.request.side_effect = OSError('sent once')
            with patch.object(control, 'phase'), patch.object(control.time, 'sleep'), \
                 patch.object(control, 'connection', side_effect=[lost, next_conn]) as new, \
                 self.assertRaises(OSError):
                control.post('test.invalid', b'opaque frame')
            self.assertEqual(lost.request.call_count+next_conn.request.call_count, 1)
            self.assertEqual(new.call_count, 2 if where == 'connect' else 1)
            lost.close.assert_called_once()

    def test_reject_unexpected_data_and_metadata(self):
        packet = control.packet(b'frame', b'certificate')
        for bad in (packet + b'\n', packet[:-1], b'not JSON', b' '*(2*control.MAX+1)):
            with self.assertRaises(ValueError):
                control.unpack(bad, control.sha(b'certificate'))
        with self.assertRaises(ValueError):
            control.validate_ready(dict(run='1', host='a.trycloudflare.com',
                                        certificate='bad', extra='ignored'), '1')


if __name__ == '__main__':
    unittest.main()
