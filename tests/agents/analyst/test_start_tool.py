"""agents/analyst/start_tool.py against a stand-in for the receiver, over TLS on the loopback address."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from agents.analyst.start_tool import POINTS, __file__ as start_tool, start
from shared.store import Store
from services.paca_receiver.request_handler import tls_context
from services.paca_receiver.start_draft import __doc__ as start_draft_text, check_start_request
from tests.helpers.receiver import START_SECRET, certificate, settings


class StandIn(BaseHTTPRequestHandler):
    def do_POST(self):
        self.server.seen.append((self.path, self.headers, self.rfile.read(int(self.headers['Content-Length']))))
        status, body = self.server.gives
        if status:      # else the connection ends without an answer
            self.wfile.write(f'HTTP/1.0 {status} x\r\nLocation: {self.path}\r\n\r\n{body}'.encode())


@unittest.skipUnless(shutil.which('openssl'), 'needs openssl to make a certificate')
class StartToolTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        certificate(self.dir)
        self.secret, self.cfg = Path(self.dir, 'secret'), settings(self.dir)
        self.secret.write_text(START_SECRET + '\n')
        self.secret.chmod(0o600)
        self.server = HTTPServer(('127.0.0.1', 0), StandIn)
        self.server.socket = tls_context(self.cfg['paca_receiver']).wrap_socket(
            self.server.socket, server_side=True)
        self.server.seen, self.server.gives = [], (200, '{"result": "started"}')
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close()))
        self.url = f'https://127.0.0.1:{self.server.server_port}/paca/start'
        self.env = {'DEVLOOP_START_URL': self.url, 'DEVLOOP_START_SECRET_FILE': str(self.secret),
                    'DEVLOOP_START_CERT_FILE': os.path.join(self.dir, 'cert_file')}

    def says(self, words, args=None, sent=1, **env):
        self.server.seen.clear()
        text = start({'key': 'DEV-8'} if args is None else args, dict(self.env, **env))
        self.assertIn(words, text)
        self.assertEqual((text.startswith('Started'), len(self.server.seen)), (words.startswith('Started'), sent), text)
        self.assertNotRegex(text, f'{START_SECRET}|127.0.0.1|{self.server.server_port}|{self.dir}|again|retry')

    def test_the_receiver_takes_each_call_as_a_request_of_its_own(self):
        for _ in range(2):
            self.says('Started: DEV-8 is in Todo. The comment that records the approval is there.')
            (path, headers, raw), = self.server.seen
            took = check_start_request(self.cfg, Store(self.cfg, 'devloop-paca-receiver'), START_SECRET.encode(),
                                       headers, lambda n: raw)
            self.assertEqual((path, took), ('/paca/start', (200, 'accepted', 'DEV-8')))

    def test_the_secret_is_the_bytes_of_its_file(self):
        secret = b'\xff\r\n\xfe'       # no UTF-8, and a line break that a read as text changes
        self.secret.write_bytes(secret + b'\n')
        self.says('Started: DEV-8')
        (_, headers, raw), = self.server.seen
        self.assertEqual(check_start_request(self.cfg, Store(self.cfg, 'devloop-paca-receiver'), secret, headers,
                                             lambda n: raw), (200, 'accepted', 'DEV-8'))

    def test_each_answer_in_words(self):
        rows = start_draft_text.split('of the checks:')[1].strip().splitlines()
        self.assertEqual({n for row in rows for n in row.strip().split('  ')[0].split(', ')}, set(POINTS))
        cases = [(200, '{"result": "started", "record": "missing"}', 'Started: DEV-8 is in Todo. The comment that '
                  'records the approval is missing'), (409, '', 'This request for DEV-8 was already taken')]
        cases += [(200, json.dumps({'result': 'refused', 'point': name}), f'This did not start DEV-8: {words}.')
                  for name, words in POINTS.items()]
        cases += [(status, '', f'refused the request (HTTP {status})') for status in (400, 401, 404, 503)]
        cases += [(status, text, 'not known whether DEV-8') for status, text in (
            (200, '{"result": "unknown", "http": 0}'), (0, ''), (200, '<html>'), (302, ''), (502, ''))]
        for *self.server.gives, words in cases:
            self.says(words)

    def test_what_is_not_sent(self):
        for args in ({}, [], 'DEV-8', {'key': 'DEV-8', 'way': 'x'}, {'key': 'dev-8'}, {'key': 'DEV-8\n'}, {'key': 8}):
            self.says('Nothing was sent: the tool takes the key', args, sent=0)
        for name, value, words in (
                ('CERT_FILE', '', 'reached (SSLCertVerificationError)'), ('CERT_FILE', str(self.secret), 'not set up'),
                ('URL', self.url.replace('127.0.0.1', '127.1'), 'reached (SSLCertVerificationError)'),   # no name of it
                ('URL', 'https://127.0.0.1:1/', 'reached (ConnectionRefusedError)'), ('URL', '', 'not set up'),
                ('URL', self.url.replace('https', 'http'), 'not set up'), ('SECRET_FILE', '', 'not set up'),
                ('SECRET_FILE', tempfile.mkstemp(dir=self.dir)[1], 'not set up')):      # empty, with mode 0600
            self.says(words, sent=0, **{f'DEVLOOP_START_{name}': value})
        self.secret.chmod(0o640)
        self.says('not set up', sent=0)

    def test_a_secret_file_open_to_group_or_others_is_not_read(self):
        with open(self.secret, 'rb') as file, mock.patch('agents.analyst.start_tool.open', mock.mock_open(
                read_data=START_SECRET.encode()), create=True) as opened:
            opened.return_value.fileno.return_value = file.fileno()     # the mode is that of a real file
            for mode in (0o640, 0o604):
                with self.subTest(oct(mode)):
                    self.secret.chmod(mode)
                    self.says('not set up', sent=0)
                    opened.return_value.read.assert_not_called()
            self.secret.chmod(0o600)
            self.says('Started: DEV-8')

    def test_a_certificate_that_an_authority_signed_is_enough_alone(self):
        own = os.path.join(self.dir, 'own')
        Path(self.dir, 'more').write_text('subjectAltName=IP:127.0.0.1\nauthorityKeyIdentifier=keyid\n')
        for args in ('req -new -newkey rsa:2048 -nodes -subj /CN=receiver -keyout own_key -out asks',
                     'x509 -req -in asks -CA cert_file -CAkey key_file -set_serial 2 -extfile more -out own'):
            subprocess.run(['openssl', *args.split()], cwd=self.dir, check=True, capture_output=True)
        self.says('reached (SSLCertVerificationError)', sent=0, DEVLOOP_START_CERT_FILE=own)    # not the one shown yet
        self.server.socket.context.load_cert_chain(own, own + '_key')
        self.says('Started: DEV-8', DEVLOOP_START_CERT_FILE=own)

    def test_it_speaks_mcp_and_needs_nothing_of_the_kit(self):
        alone = shutil.copy(start_tool, os.path.join(self.dir, 'alone.py'))
        call = {'id': 3, 'method': 'tools/call', 'params': {'name': 'start_draft', 'arguments': {'key': 'DEV-8'}}}
        asks = [{'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
                {'method': 'notifications/initialized'}, {'id': 2, 'method': 'tools/list'}, call,
                {'id': 6, 'method': 'ping'},
                dict(call, id=4, params={'name': 'start_draft'}), dict(call, id=5, params={'name': 'other'})]
        res = subprocess.run([sys.executable, '-I', alone], input='\n'.join(map(json.dumps, asks)), env=self.env,
                             capture_output=True, text=True, timeout=30)
        first, tools, started, pong, refused, other = [json.loads(line) for line in res.stdout.splitlines()]
        self.assertEqual((first['id'], first['result']['protocolVersion'], res.stderr), (1, '2025-06-18', ''))
        self.assertEqual(pong, {'jsonrpc': '2.0', 'id': 6, 'result': {}})
        self.assertEqual([(tool['name'], [*tool['inputSchema']['properties']]) for tool in tools['result']['tools']],
                         [('start_draft', ['key'])])
        self.assertIn('Started: DEV-8', started['result']['content'][0]['text'])
        self.assertEqual([x['result']['isError'] for x in (started, refused)] + ['error' in other], [False, True, True])
