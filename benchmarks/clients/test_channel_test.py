"""No external service. Exercise only the fixed HTTPS payload and identity checks."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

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
