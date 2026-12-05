import importlib.util
import sys
import unittest
from pathlib import Path

from progress_viewer.steering import ProxyAppServer, weekly_remaining

PROJECT = Path(__file__).resolve().parent.parent

PROXY_FIXTURE = """
import json
import os
from wsproto import ConnectionType, WSConnection
from wsproto.events import AcceptConnection, Request, Ping, TextMessage

protocol = WSConnection(ConnectionType.SERVER)
text = ''
while data := os.read(0, 65536):
    protocol.receive_data(data)
    for event in protocol.events():
        if isinstance(event, Request):
            os.write(1, protocol.send(AcceptConnection()))
        elif isinstance(event, TextMessage):
            text += event.data
            if not event.message_finished:
                continue
            request = json.loads(text)
            text = ''
            if 'id' not in request:
                continue
            result = {} if request['method'] == 'initialize' else {'data': ['session-✓']}
            reply = json.dumps({'id': request['id'], 'result': result}, ensure_ascii=False)
            outgoing = protocol.send(Ping(payload=b'keepalive'))
            outgoing += protocol.send(TextMessage(data=reply[:8], message_finished=False))
            outgoing += protocol.send(TextMessage(data=reply[8:]))
            for offset in range(0, len(outgoing), 3):
                os.write(1, outgoing[offset:offset + 3])
"""


class InstallationTest(unittest.TestCase):
    def test_weekly_remaining_uses_duration_and_preserves_zero(self):
        short = {'windowDurationMins': 300, 'usedPercent': 13}
        weekly = {'windowDurationMins': 10080, 'usedPercent': 59}
        self.assertEqual(weekly_remaining({'rateLimits': {'primary': short, 'secondary': weekly}}), 41)
        self.assertEqual(weekly_remaining({'rateLimits': {'primary': dict(weekly, usedPercent=100)}}), 0)
        self.assertIsNone(weekly_remaining({'rateLimits': {'primary': short}}))
        self.assertIsNone(weekly_remaining({}))
        with self.assertRaises(ValueError):
            weekly_remaining(None)

    def test_install_guide_contains_the_complete_reporting_block(self):
        install = (PROJECT / 'INSTALL.md').read_text(encoding='utf-8')
        copied = install.split('<!-- reporting-block:start -->\n````markdown\n', 1)[1].split(
            '````\n<!-- reporting-block:end -->', 1)[0]
        self.assertEqual(copied, (PROJECT / 'docs' / 'REPORTING.md').read_text(encoding='utf-8'))


@unittest.skipUnless(importlib.util.find_spec('wsproto'), 'optional Windows transport dependency')
class ProxyTest(unittest.TestCase):
    def test_proxy_handshake_and_fragmented_rpc_response(self):
        with ProxyAppServer(command=[sys.executable, '-c', PROXY_FIXTURE]) as client:
            self.assertEqual(client.request('thread/loaded/list', {}), {'data': ['session-✓']})
        self.assertIsNotNone(client.transport.process.poll())

    def test_missing_proxy_daemon_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, 'Codex'):
            with ProxyAppServer(command=[sys.executable, '-c', 'pass']):
                self.fail('An exited proxy must never initialize')
