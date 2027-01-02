"""services/paca_receiver/receiver.py: the receiver itself, over TLS and as a process. What it answers, that it answers
while work hangs, what its log says, and that it starts only with complete settings."""
import http.client
import json
import os
import queue
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from unittest import mock

from shared.kit_folder import KIT_FOLDER as ROOT
from setup.update.toml_text import toml_text
from services.paca_receiver.board_reader import board_reader_loop, start_board_reader
from services.paca_receiver.receiver import MAX_WAITING_EVENTS, IncomingRequestServer, main
from services.paca_receiver.request_handler import IncomingRequestHandler  # only for the patches of names in that file
from services.paca_receiver.start_draft import check_start_request, start_path
from shared.reread_settings import SettingsReader  # only for the patch of a name in that file
from shared.store import Store
from shared.paca.api import PacaError
from shared.settings import PACA_NAMES
from tests.helpers.paca import PROJECT, uid
from tests.helpers.receiver import (COMMENT, PACA_KEY, SECRET, START_SECRET, TEXT, SettingsStay, asks, body,
                                    certificate, settings, signed, start_body)


@unittest.skipUnless(shutil.which('openssl'), 'needs openssl to make a certificate')
class ServerTest(unittest.TestCase):
    """The receiver itself, over TLS on the loopback address, with a certificate that is made here."""

    @classmethod
    def setUpClass(cls):
        cls.made = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.made)
        certificate(cls.made)

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for name in ('cert_file', 'key_file'):
            shutil.copy(os.path.join(self.made, name), self.dir)
        self.write_secret(SECRET + '\n')
        self.cfg = settings(self.dir)
        self.first_read = threading.Event()   # the board reader's line about a read comes before the read itself
        for patch in (mock.patch('services.paca_receiver.board_reader.read_board_and_hand_over',
                                 lambda cfg, store: self.first_read.set()),   # no board is read here
                      mock.patch('services.paca_receiver.board_reader.CHECK_EVERY_SECONDS', 0.01)):
            patch.start()
            self.addCleanup(patch.stop)

    def write_secret(self, text, mode=0o600, name='secret_file'):
        path = os.path.join(self.dir, name)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(text)
        os.chmod(path, mode)

    def start(self, waiting=MAX_WAITING_EVENTS):
        ended, work = threading.Event(), board_reader_loop

        def loop(*args):
            try:
                work(*args)
            except SystemExit:
                ended.set()

        def end_reader():   # one that goes on would read the board in the middle of another test
            with mock.patch('services.paca_receiver.board_reader.read_board_and_hand_over', side_effect=SystemExit):
                board_events.put({})
                self.assertTrue(ended.wait(20))
        store, board_events = Store(self.cfg, 'devloop-paca-receiver'), queue.Queue(waiting)
        self.settings_reader = SettingsStay(self.cfg)
        server = IncomingRequestServer(self.settings_reader, store, board_events, queue.Queue(waiting))
        server.daemon_threads = False       # server_close() then waits for the threads of the requests
        with mock.patch('services.paca_receiver.board_reader.board_reader_loop', loop):
            start_board_reader(self.settings_reader, store, board_events)
        self.addCleanup(end_reader)
        self.port = server.server_address[1]
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()

    def connection(self):
        trust = ssl.create_default_context(cafile=os.path.join(self.dir, 'cert_file'))
        return http.client.HTTPSConnection('127.0.0.1', self.port, timeout=5, context=trust)

    def send(self, raw, headers=None, method='POST', path='/paca'):
        conn = self.connection()
        self.addCleanup(conn.close)
        conn.request(method, path, raw, signed(raw) if headers is None else headers)
        res = conn.getresponse()
        return res.status, res.read()

    def log(self, *words):
        """The log, as soon as it holds all of `words`."""
        for _ in range(500):
            try:
                with open(os.path.join(self.cfg['state_dir'], 'devloop-paca-receiver', 'log.md')) as fh:
                    text = fh.read()
            except FileNotFoundError:
                text = ''
            if all(word in text for word in words):
                return text
            time.sleep(0.01)
        self.fail(f'not in the log: {words}\n{text}')

    def test_an_accepted_event_is_only_logged_and_nothing_secret_is(self):
        self.start()
        raw = body('task.comment.added')
        self.assertEqual(self.send(raw), (200, b''))
        wrong = dict(signed(raw), **{'X-Paca-Signature': 'sha256=' + 'ab' * 32})
        self.assertEqual(self.send(raw, wrong), (401, b''))
        self.assertEqual(self.send(b'', method='GET'), (501, b''))
        text = self.log('200 accepted', f'"comment_id": "{COMMENT}"', '401 a missing or wrong signature',
                        '501 not a POST request')
        for secret in (SECRET, signed(raw)['X-Paca-Signature'][7:], 'ab' * 32, TEXT, 'Log in'):
            self.assertNotIn(secret, text)
        self.assertEqual(os.listdir(self.cfg['state_dir']), ['devloop-paca-receiver'])
        self.assertEqual(set(os.listdir(os.path.join(self.cfg['state_dir'], 'devloop-paca-receiver')))
                         - {'heartbeat'}, {'log.md'})       # the board reader writes that at each turn

    def test_another_path(self):
        self.start()
        for path in ('/', '/paca/', '/paca?x=1'):
            self.assertEqual(self.send(body('task.created'), path=path), (404, b''))
        self.log('404 another path')

    def start_with_its_secret(self):
        self.write_secret(START_SECRET + '\n', name='start_secret_file')
        self.write_secret(PACA_KEY, name='paca.key')
        self.cfg['paca']['key_file'] = os.path.join(self.dir, 'paca.key')
        self.cfg['paca_receiver']['start_secret_file'] = os.path.join(self.dir, 'start_secret_file')
        self.start()

    def test_without_its_secret_there_is_no_path_to_start_a_draft(self):
        self.start()
        raw = start_body()
        with mock.patch('services.paca_receiver.request_handler.start') as start:
            for headers in (asks(raw), asks(raw, SECRET), asks(raw, ''), signed(raw)):
                self.assertEqual(self.send(raw, headers, path='/paca/start'), (404, b''))
        start.assert_not_called()
        for path, found in (('/', '/start'), ('/a/', '/a/start'), ('/start', '/start/start')):   # never the webhook's
            self.assertEqual(start_path({'path': path}), found)

    def test_a_request_to_start_a_draft_has_its_own_answer(self):
        self.start_with_its_secret()
        raw, answer = start_body(), {'result': 'refused', 'point': 'type'}
        with mock.patch('services.paca_receiver.request_handler.start', return_value=answer) as start:
            status, text = self.send(raw, asks(raw), path='/paca/start')
            self.assertEqual((status, json.loads(text)), (200, answer))
            self.assertEqual(self.send(raw, asks(raw), path='/paca/start'), (409, b''))
            self.assertEqual(self.send(raw, asks(raw, SECRET), path='/paca/start'), (401, b''))
            self.assertEqual(self.send(raw, signed(raw, START_SECRET)), (401, b''))     # not good for a webhook
            self.assertEqual(self.send(body('task.created')), (200, b''))
        self.assertEqual([call.args[:3] for call in start.mock_calls], [(self.cfg, 'DEV-8', 'chat')])
        text = self.log('200 DEV-8 by chat: {"result": "refused", "point": "type"}', '409 this request for DEV-8 was')
        for secret in (START_SECRET, SECRET, PACA_KEY, asks(raw)['X-Devloop-Signature'][7:]):
            self.assertNotIn(secret, text)

    def test_a_request_works_with_one_set_of_settings_and_the_next_one_with_the_new(self):
        self.start_with_its_secret()
        new = dict(self.cfg, paca=dict(self.cfg['paca'], project_id=uid(2)),
                   paca_receiver=dict(self.cfg['paca_receiver'], path='/new', secret_file='/nowhere'))

        def check(*args):
            self.settings_reader.last_good = new    # the board reader reads them in the middle of the request
            return check_start_request(*args)
        with mock.patch('services.paca_receiver.request_handler.check_start_request', check), \
                mock.patch('services.paca_receiver.request_handler.start', return_value={}) as start:
            self.assertEqual(self.send(body('task.created'))[0], 200)
            for raw in (start_body('DEV-8'), start_body('DEV-9')):      # the paths and the secrets are still the first
                self.assertEqual(self.send(raw, asks(raw), path='/paca/start')[0], 200)
            self.assertEqual(self.send(body('task.created'))[0], 403)
        self.assertEqual([call.args[:2] for call in start.mock_calls], [(self.cfg, 'DEV-8'), (new, 'DEV-9')])

    def test_the_answer_to_a_start_comes_before_the_connection_is_cut(self):
        go = threading.Event()
        self.addCleanup(self.log, 'start of DEV-8 by chat: ')     # the last that the thread which hangs writes
        self.addCleanup(go.set)
        raw = start_body()

        def hangs(cfg):
            go.wait(20)
            raise PacaError(0, 'too late')
        with mock.patch('services.paca_receiver.request_handler.CONNECTION_TIMEOUT_SECONDS', 3), \
                mock.patch('services.paca_receiver.start_draft.Paca', hangs):
            self.cfg['paca']['task_prefix'] = 'DEV'
            self.start_with_its_secret()
            status, text = self.send(raw, asks(raw), path='/paca/start')
        self.assertEqual((status, json.loads(text)), (200, {'result': 'refused', 'point': 'time'}))

    def test_the_secret_is_any_text_without_the_space_around_it(self):
        for secret in ('one two three', 'schl\xfcssel'):
            self.write_secret(f' {secret} \n')
            self.start()
            raw = body('task.created')
            self.assertEqual(self.send(raw, signed(raw, secret)), (200, b''))
            self.assertEqual(self.send(raw)[0], 401)

    def test_it_answers_while_the_work_on_a_board_event_hangs(self):
        self.start()
        go, done = threading.Event(), []
        self.addCleanup(go.set)

        def look(cfg, store):
            go.wait(20)
            done.append(1)
        self.assertTrue(self.first_read.wait(20), 'the board was not read at the start')
        with mock.patch('services.paca_receiver.board_reader.read_board_and_hand_over', look):
            self.assertEqual(self.send(body('task.created'))[0], 200)
            self.log('the board is read: a board event')
            os.remove(heartbeat := os.path.join(self.cfg['state_dir'], 'devloop-paca-receiver', 'heartbeat'))
            self.assertEqual(self.send(body('task.updated'))[0], 200)
            self.assertEqual((done, os.path.exists(heartbeat)), ([], False))      # only the board reader writes it
            go.set()
            for _ in range(500):
                if len(done) < 2:
                    time.sleep(0.01)
        self.assertEqual(done, [1, 1])

    def test_a_log_that_cannot_be_written_ends_nothing(self):
        self.start()
        with mock.patch.object(Store, 'log', side_effect=OSError(28, 'No space left on device')), \
                mock.patch.object(sys, 'stderr') as err:
            self.assertEqual(self.send(body('task.created'))[0], 200)
            for _ in range(500):
                if 'board event {' not in str(err.mock_calls):
                    time.sleep(0.01)
            self.assertIn('board event {', str(err.mock_calls))
        self.send(body('task.updated'))
        self.log('board event {"event": "task.updated"')

    def test_a_board_event_that_finds_the_queue_full_is_answered_with_503(self):
        self.start(waiting=1)
        go, busy = threading.Event(), threading.Event()
        self.addCleanup(go.set)
        self.assertTrue(self.first_read.wait(20), 'the board was not read at the start')
        with mock.patch('services.paca_receiver.board_reader.read_board_and_hand_over',
                        lambda cfg, store: (busy.set(), go.wait(20))):
            self.assertEqual(self.send(body('task.created'))[0], 200)
            busy.wait(5)
            self.assertEqual([self.send(body('task.updated'))[0] for _ in range(2)], [200, 503])
            self.assertEqual(self.send(body('webhook.test'))[0], 200)
        self.log('503 1 board events wait already, this one is lost: {"event": "task.updated"')

    def test_a_slow_client_is_cut_and_holds_nobody(self):
        with mock.patch('services.paca_receiver.request_handler.CONNECTION_TIMEOUT_SECONDS', 1):
            self.start()
            silent = socket.create_connection(('127.0.0.1', self.port), timeout=5)   # never begins with TLS
            self.addCleanup(silent.close)
            slow = self.connection()
            self.addCleanup(slow.close)
            slow.connect()
            self.assertEqual(self.send(body('task.created'))[0], 200)
            with self.assertRaises(OSError):   # a byte now and then does not help
                for _ in range(100):
                    slow.sock.sendall(b'P')
                    time.sleep(0.05)
            self.assertEqual(silent.recv(1), b'')
            self.log('a connection was cut after 1 seconds')

    def test_without_tls_there_is_no_answer(self):
        self.start()
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        self.addCleanup(conn.close)
        with self.assertRaises((OSError, http.client.HTTPException)):
            conn.request('POST', '/paca', body('task.created'), signed(body('task.created')))
            conn.getresponse()
        self.log('a connection failed: ')

    # Nothing listens at this address: the reads of the board fail, and that must not end it.
    PACA = {'url': 'http://127.0.0.1:1', 'key_file': '/nowhere', 'task_prefix': 'DEV', 'accounts': {'analyst': uid(44)},
            'members': {role: uid(300 + i) for i, role in enumerate(PACA_NAMES['members'])}}

    def write_settings(self, project=PROJECT, **changes):
        shutil.copy(os.path.join(ROOT, 'workplace.toml'), self.dir)
        with open(os.path.join(self.dir, 'workplace.local.toml'), 'w') as fh:
            fh.write(toml_text({'paca': dict(self.PACA, project_id=project),
                                'paca_receiver': dict(self.cfg['paca_receiver'], port=self.port, **changes)}))

    def run_it(self, **changes):
        """The receiver as a process, with the settings of this test."""
        self.write_settings(**changes)
        res = subprocess.Popen([sys.executable, os.path.join(ROOT, 'bin', 'devloop'), 'paca_receiver'], text=True,
                               env=dict(os.environ, DEVLOOP_KIT=self.dir), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(res.communicate)
        self.addCleanup(res.kill)
        return res

    def test_settings_with_which_it_does_not_start_are_wrong_while_it_runs_too(self):
        self.port = 9890
        self.write_settings()
        with open(ROOT / 'workplace.local.example.toml', 'rb') as fh:
            not_an_id = tomllib.load(fh)['paca']['project_id']
        with mock.patch.dict(os.environ, DEVLOOP_KIT=self.dir), mock.patch('sys.argv', ['paca_receiver']), \
                mock.patch('services.paca_receiver.receiver.IncomingRequestServer') as server, \
                mock.patch('services.paca_receiver.receiver.start_board_reader') as start_reader, \
                mock.patch('services.paca_receiver.receiver.start_comment_reader') as start_comment_reader, \
                mock.patch('shared.program_state.open', lambda *args, **how: self.enterContext(open(*args, **how)),
                           create=True), \
                mock.patch('shared.reread_settings.notify_user') as notify:
            main()
            settings_reader = start_reader.call_args.args[0]
            self.assertIs(server.call_args.args[0], settings_reader)
            self.assertIs(start_comment_reader.call_args.args[0], settings_reader)
            for project in (not_an_id, ''):
                self.write_settings(project=project)
                self.assertEqual(settings_reader.settings_for_this_round()['paca']['project_id'], PROJECT)
                notify.assert_called_once()
        self.log('the last good ones stay: paca.project_id; ', 'the last good ones stay: paca; ')

    def test_it_starts_only_with_complete_settings_and_a_secret(self):
        with socket.create_server(('127.0.0.1', 0)) as free:
            self.port = free.getsockname()[1]
        for start, words in ((lambda: self.run_it(project=''), 'paca is unfinished, empty: project_id'),
                             (lambda: self.run_it(cert_file=''), 'paca_receiver is unfinished, empty: cert_file'),
                             (lambda: self.run_it(address='0.0.0.0'), 'every interface'),
                             (lambda: self.run_it(key_file='/nowhere'), 'paca_receiver.cert_file and key_file'),
                             (lambda: self.write_secret(SECRET, 0o644) or self.run_it(), 'needs mode 0600'),
                             (lambda: self.write_secret(' \n') or self.run_it(), 'is empty'),
                             (lambda: os.remove(os.path.join(self.dir, 'secret_file')) or self.run_it(), 'cannot read')):
            res = start()
            try:
                self.assertIn(words, res.communicate(timeout=10)[1])
            except subprocess.TimeoutExpired:
                self.fail(f'it started, without: {words}')
            self.assertEqual(res.returncode, 1)
        self.write_secret(SECRET)
        self.write_secret(PACA_KEY, name='paca.key')
        self.PACA = dict(self.PACA, key_file=os.path.join(self.dir, 'paca.key'))
        for name, text, words in (('secret_file', SECRET, 'of its own'), ('start', PACA_KEY, 'of its own'),
                                  ('start', '', 'is empty')):
            self.write_secret(text, name=name)
            res = self.run_it(start_secret_file=os.path.join(self.dir, name))
            self.assertIn(words, res.communicate(timeout=10)[1])
        self.PACA = dict(self.PACA, key_file='/nowhere')
        self.run_it()
        self.log('devloop-paca-receiver started')
        self.assertEqual(self.send(body('task.created'))[0], 200)
        self.log('the pass failed (1 in a row): ', 'board event {')     # main() gave both the same queue
        self.assertEqual(self.send(body('task.comment.added'))[0], 200)
        self.log(f'the comment {COMMENT} was not read, so it starts nothing: ')     # and the comment reader its own
        self.assertEqual(self.send(body('webhook.test'))[0], 200)


if __name__ == '__main__':
    unittest.main()
