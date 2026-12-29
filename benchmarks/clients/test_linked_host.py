"""Exercise the complete authenticated fixture exchange with in-memory pipes only."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_joint
import linked_host as host
from linked_host import endpoint, study_tls
import test_linked_delivery as delivery


class LinkedHost(unittest.TestCase):
    def test_32_records_use_the_approved_order_and_a_matching_receipt(self):
        peer = delivery.Loopback()
        expected = [delivery.run_case(i, peer) for i in range(4)]
        console = BytesIO(b'boot\r\n'+b''.join(b'EXCHANGE '+k+b' '+body+b'\n' for k, body in peer.frames))
        sink = BytesIO()
        raw = json.dumps(dict(controls=expected)).encode()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        client, server = folder/'client', folder/'server'
        client.mkdir(mode=0o700)
        server.mkdir(mode=0o700)
        pin = endpoint.identity(client)
        endpoint.identity(server)
        cert = endpoint.private(server)[0].read_text()
        endpoint.publish(client/'ready.json', dict(host='valid.trycloudflare.com', run='1234', certificate=cert))
        link = host.Delivery(server, '1234', pin)
        tls = study_tls.Server(*endpoint.private(server), endpoint.private(client)[0].read_bytes(),
                               '1234', link.handle)

        hellos = []

        def post(domain, packet, limit, *, initial=False):
            hellos.append(initial)
            self.assertEqual(domain, 'valid.trycloudflare.com')
            _, flight = endpoint.unpack(packet, pin, limit)
            return tls.step(flight)

        def run():
            output = link._console(console, sink)
            link.outgoing.put_nowait(b'checked '+raw)
            return output

        # Only the independent grader is external to this in-memory conversation.
        with patch.object(endpoint, 'post', side_effect=post), ThreadPoolExecutor(1) as pool, \
                patch.object(check_joint, 'review_delivery', return_value=(4, 2)) as grade:
            worker = pool.submit(run)
            receipt = host.desktop(client, '1234')
            self.assertEqual(worker.result(timeout=2), b'boot\r\n')
            grade.assert_called_once()
        self.assertEqual(hellos, [True]+[False]*(len(hellos)-1))
        self.assertEqual((client/'delivery.json').read_bytes(), raw)
        self.assertEqual(receipt, dict(tls.receipt(), synthetic=True, frames=32, result_sha256=host.sha(raw)))
        self.assertTrue(link.finished)
        self.assertEqual([line.split()[1] for line in sink.getvalue().splitlines()], list(host.KEYS))

    def test_console_rejects_malformed_frames(self):
        for line in (b'EXCHANGE ', b'EXCHANGE mu-a-no-2 {}\n', b'EXCHANGE mu-a-no-1 \n',
                     b'EXCHANGE unknown x\n', b'partial'):
            link = host.Delivery(None, '1234', 'pin')
            with self.assertRaises(ValueError):
                link._console(BytesIO(line), BytesIO())
            self.assertTrue(link.outgoing.empty())

    def test_reject_wrong_response_and_duplicate_start(self):
        for reply in (b'begin', b'poll', b'mu-a-no-1 {}', b'mu-a-no-2 true'):
            link = host.Delivery(None, '1234', 'pin')
            link.outgoing.put_nowait(b'mu-a-no-1 {}')
            self.assertEqual(link.handle(b'begin'), b'mu-a-no-1 {}')
            with self.assertRaises(ValueError):
                link.handle(reply)
            self.assertTrue(link.incoming.empty())


if __name__ == '__main__':
    unittest.main()
