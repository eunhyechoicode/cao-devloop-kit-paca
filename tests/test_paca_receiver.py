"""paca-receiver: what it refuses, what becomes a board event, and that it answers while work hangs."""
import hashlib
import hmac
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
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from services.paca_receiver.board_reader import board_reader_loop, start_board_reader  # noqa: E402
from services.paca_receiver.receiver import MAX_WAITING_EVENTS, IncomingRequestServer  # noqa: E402
from services.paca_receiver.request_handler import IncomingRequestHandler  # noqa: E402
from services.paca_receiver.signed_request import is_recent  # noqa: E402
from services.paca_receiver.start_draft import check_start_request, start_path  # noqa: E402
from shared.clock import utcnow  # noqa: E402
from shared.store import Store  # noqa: E402
from services.paca_receiver.board_webhook import check_webhook  # noqa: E402
from shared.paca.api import PacaError  # noqa: E402
from commands.workplace import PACA_NAMES  # noqa: E402
from test_paca_api import CONDUCTOR, DANA, PROJECT, uid  # noqa: E402

SECRET, TEXT = 'the-shared-secret', 'Please start with the login page.'
START_SECRET, PACA_KEY = 'the-secret-of-the-start', 'paca-key-of-the-conductor'
TASK, COMMENT, ACCOUNT = uid(108), uid(801), uid(901)
DATA = {'task.created': {'title': 'Log in'},
        'task.updated': {'changes': [{'field': 'assignee_ids', 'old': [], 'new': [CONDUCTOR]}]},
        'task.comment.added': {'comment_id': COMMENT, 'text': TEXT},
        'webhook.test': {'message': 'This is a test event from Paca webhooks.'}}


def sent(seconds_ago=0, decimals='.123456789'):
    return (utcnow() - timedelta(seconds=seconds_ago)).strftime('%Y-%m-%dT%H:%M:%S') + decimals + 'Z'


def body(event, /, **changes):
    """A body as the plugin sent it in the trial with Paca v0.24.0. A service account is a `user` there; actor.id is
    a member's id for a comment and an account's id for the rest. The test event is as the plugin's source has it."""
    actor = DANA if event.startswith('task.comment') else ACCOUNT
    out = {'event': event, 'webhook_id': uid(701), 'text': '[Demo] Conductor did something to task DEV-8 "Log in"',
           'task_id': TASK, 'task_alias': 'DEV-8', 'project_id': PROJECT, 'actor_id': actor,
           'actor': {'id': actor, 'name': 'Conductor', 'type': 'user'}, 'occurred_at': sent(1), 'sent_at': sent(),
           'data': dict(DATA.get(event, {}), project_name='Demo', url='https://paca.example.org/tasks/8')}
    if event == 'webhook.test':
        out.update(task_id=None, task_alias='', actor_id=None, actor={'name': 'Someone'}, occurred_at=None)
    return json.dumps({k: v for k, v in dict(out, **changes).items() if v != 'left out'}).encode()


def signed(raw, secret=SECRET):
    return {'Content-Type': 'application/json', 'Content-Length': str(len(raw)),
            'X-Paca-Signature': 'sha256=' + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()}


def asks(raw, secret=START_SECRET):
    """The headers of a request to start a draft."""
    headers = signed(raw, secret)
    return dict(headers, **{'X-Devloop-Signature': headers.pop('X-Paca-Signature')})


def start_body(key='DEV-8', **changes):
    return json.dumps(dict({'key': key, 'sent_at': sent()}, **changes)).encode()


def certificate(folder):
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=localhost',
                    '-addext', 'subjectAltName=IP:127.0.0.1', '-keyout', os.path.join(folder, 'key_file'),
                    '-out', os.path.join(folder, 'cert_file')], check=True, capture_output=True)


def settings(folder, **changes):
    return {'state_dir': os.path.join(folder, 'state'), 'paca': {'project_id': PROJECT}, 'paca_receiver': dict({
        'address': '127.0.0.1', 'port': 0, 'path': '/paca', 'max_body_bytes': 5000, 'max_age_seconds': 300,
        'read_interval_seconds': 600, 'open_within_seconds': 900,
        **{name: os.path.join(folder, name) for name in ('cert_file', 'key_file', 'secret_file')}}, **changes)}


class CheckWebhookTest(unittest.TestCase):
    def decide(self, raw, headers=None, read=None):
        return check_webhook(settings('/srv'), SECRET.encode(), signed(raw) if headers is None else headers,
                             read or (lambda n: raw[:n]))

    def refused(self, status, word, *args, **more):
        got = self.decide(*args, **more)
        self.assertEqual((got[0], got[2]), (status, None), got)
        self.assertIn(word, got[1])

    def test_the_three_events_become_board_events_without_a_persons_text(self):
        board_event = {'task_id': TASK, 'task_alias': 'DEV-8', 'actor_id': ACCOUNT, 'actor': ACCOUNT}
        for event in ('task.created', 'task.updated'):
            self.assertEqual(self.decide(body(event)), (200, 'accepted', dict(board_event, event=event)))
        self.assertEqual(self.decide(body('task.comment.added'))[2], dict(
            board_event, event='task.comment.added', actor_id=DANA, actor=DANA, comment_id=COMMENT))

    def test_a_text_in_the_place_of_an_id_does_not_get_into_the_board_event(self):
        for text in (TEXT, {'text': TEXT}, 'a' * 101, 4711, '', None):
            raw = body('task.comment.added', data={'comment_id': text}, task_id=text, task_alias=text, actor_id=text,
                       actor={'id': text})
            self.assertEqual(self.decide(raw), (200, 'accepted', {
                'event': 'task.comment.added', 'task_id': None, 'task_alias': None, 'actor_id': None, 'actor': None,
                'comment_id': None}), text)
            self.assertEqual(self.decide(body('task.created', event=text)), (200, 'null is not used', None), text)

    def test_the_test_event_and_the_other_events_are_answered_and_dropped(self):
        for event in ('webhook.test', 'task.deleted', 'task.comment.updated', 'agent.session.started'):
            self.assertEqual(self.decide(body(event)), (200, f'"{event}" is not used', None))

    def test_a_size_over_the_limit_or_none_is_refused_before_anything_is_read(self):
        read = mock.Mock(side_effect=AssertionError('the body was read'))
        for length, status in (('5001', 413), ('', 411), ('-1', 411), ('9' * 5000, 411)):
            self.refused(status, '', b'', dict(signed(b''), **{'Content-Length': length}), read=read)
        self.refused(411, 'Content-Length', b'', {}, read=read)
        raw = body('task.created')
        raw += b' ' * (5000 - len(raw))
        self.assertEqual(self.decide(raw)[0], 200)   # the limit itself is allowed

    def test_a_missing_or_wrong_signature_is_refused_before_the_json(self):
        raw = body('task.created')
        right = signed(raw)['X-Paca-Signature']
        for value in (None, '', right[7:], right[:-1], 'sha256=', 'sha256=\xe9', signed(raw, 'other')['X-Paca-Signature'],
                      signed(raw + b' ')['X-Paca-Signature']):
            headers = dict(signed(raw), **{'X-Paca-Signature': value})
            self.refused(401, 'signature', raw, {k: v for k, v in headers.items() if v is not None})
        self.refused(401, 'signature', b'{no json', signed(b'{no json', 'other'))
        with mock.patch('hmac.compare_digest', return_value=False) as compare:  # in constant time
            self.refused(401, 'signature', raw)
        compare.assert_called_once()

    def test_a_signed_body_that_is_not_the_plugins(self):
        for raw in (b'{no json', b'\xff', b'[]', b'null', b'{}', body('task.created', actor='left out'),
                    body('task.created', actor=None), body('task.comment.added', data=None), body('left out')):
            self.refused(400, 'form', raw)

    def test_another_project(self):
        self.refused(403, 'project', body('task.created', project_id=uid(2)))
        self.refused(403, 'project', body('webhook.test', project_id=None))

    def test_a_sent_at_that_is_missing_or_too_old(self):
        for value in ('left out', None, '', 1766657472, 'today', sent(302), sent(302, '')):
            self.refused(400, 'sent_at', body('task.created', sent_at=value))
        for value in (sent(290), sent(decimals=''), sent(decimals='.5')):
            self.assertEqual(self.decide(body('task.created', sent_at=value))[0], 200, value)


class CheckStartRequestTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.cfg = settings(self.dir)

    def decide(self, raw, headers=None, read=None):
        """Each time with a store of its own, as after a restart."""
        return check_start_request(self.cfg, Store(self.cfg, 'paca-receiver'), START_SECRET.encode(),
                                   asks(raw) if headers is None else headers, read or (lambda n: raw[:n]))

    def kept(self):
        return Store(self.cfg, 'paca-receiver').read('starts.json', {})

    def test_a_request_is_accepted_once_until_its_time_has_run_out(self):
        first, ahead = start_body(), start_body(sent_at=sent(-290))
        for raw in (first, ahead):
            self.assertEqual(self.decide(raw), (200, 'accepted', 'DEV-8'))
        for raw in (first, ahead):
            self.assertEqual(self.decide(raw)[::2], (409, None))
        self.assertEqual(self.decide(start_body('DEV-9'))[::2], (200, 'DEV-9'))
        for raw, later, status in ((first, 295, 409), (first, 302, 400), (ahead, 585, 409)):
            with mock.patch('services.paca_receiver.signed_request.utcnow',
                            lambda: utcnow() + timedelta(seconds=later)):
                self.assertEqual((self.decide(raw)[0], len(self.kept())), (status, 3), later)
        with mock.patch('services.paca_receiver.signed_request.utcnow', lambda: utcnow() + timedelta(seconds=400)):
            self.assertEqual(self.decide(start_body(sent_at=sent(-400)))[0], 200)
        self.assertFalse(is_recent(sent(-400), 300, 300))       # now it would be refused
        self.assertEqual(len(self.kept()), 2)       # the two whose time had run out are gone

    def test_what_is_not_accepted(self):
        raw = start_body()
        for headers in (asks(raw, SECRET), asks(raw, PACA_KEY), asks(raw + b' '), signed(raw, START_SECRET)):
            self.assertEqual(self.decide(raw, headers)[::2], (401, None))
        self.assertEqual(self.decide(b'{no json', asks(b'', SECRET))[0], 401)
        read = mock.Mock(side_effect=AssertionError('the body was read'))
        self.assertEqual(self.decide(raw, dict(asks(raw), **{'Content-Length': '5001'}), read)[0], 413)
        for bad in (b'{no json', b'null', b'["key", "sent_at"]', b'{"key": "DEV-8"}', start_body(way='chat'),
                    *(start_body(key) for key in (uid(108), 'DEV-0', 'dev-8', 'DEV-8\n', 'DEV-8/links', '', 8, None)),
                    *(start_body(sent_at=at) for at in (None, 'now', 1766657472, sent(302), sent(-303)))):
            self.assertEqual(self.decide(bad)[::2], (400, None), bad)
        self.assertEqual(self.kept(), {})
        with mock.patch.object(Store, 'write', side_effect=OSError(28, 'No space left on device')):
            self.assertEqual(self.decide(raw)[::2], (503, None))
        with mock.patch('services.paca_receiver.start_draft.open', create=True,
                        side_effect=PermissionError(13, 'Permission denied')):
            self.assertEqual(self.decide(raw)[::2], (503, None))
        path = Store(self.cfg, 'paca-receiver').path('starts.json')
        with open(path, 'w') as fh:
            fh.write('{"half')
        self.assertEqual(self.decide(raw)[::2], (503, None))
        with open(path) as fh:
            self.assertEqual(fh.read(), '{"half')


class Stop(BaseException):
    """Ends the board reader of a test."""


class BoardEvents(queue.Queue):
    """Waiting for a board event costs no time: the clock of the test goes on instead."""

    def __init__(self):
        super().__init__()
        self.now = 0

    def get(self, block=True, timeout=None):
        try:
            return super().get(False)
        except queue.Empty:
            self.now += timeout or 0
            if self.now > 5000:   # a read that the test waits for does not come
                raise Stop from None
            raise


class BoardReaderTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.cfg = settings(self.dir)
        self.store, self.board_events, self.reads = Store(self.cfg, 'paca-receiver'), BoardEvents(), []

    def record(self, key, state):
        os.makedirs(os.path.join(self.cfg['state_dir'], 'stories'), exist_ok=True)
        with open(os.path.join(self.cfg['state_dir'], 'stories', key + '.json'), 'w') as fh:
            json.dump({'story': key, 'state': state}, fh)

    def run_reader(self, *during):
        """Runs the board reader until it has read the board once for each of `during`, which are called in those reads.
        Returns the times of the reads and the reasons in the log."""
        left = list(during)

        def look(cfg, store):
            self.reads.append(self.board_events.now)
            waits = left.pop(0)()
            if not left:
                raise Stop
            return waits
        with mock.patch('services.paca_receiver.board_reader.read_board_and_hand_over', look), \
                self.assertRaises(Stop), mock.patch('time.monotonic', lambda: self.board_events.now):
            board_reader_loop(self.cfg, self.store, self.board_events)
        with open(self.store.path('log.md')) as fh:
            return self.reads, [line.split('the board is read: ')[1].strip() for line in fh if 'is read: ' in line]

    def test_the_board_is_read_at_the_start_and_at_the_interval(self):
        reads, why = self.run_reader(*[lambda: None] * 3)
        self.assertEqual((reads, why), ([5, 605, 1205], ['the start', 'the interval', 'the interval']))

    def test_board_events_that_wait_lead_to_one_read_and_one_during_a_read_to_one_more(self):
        def come(count):
            return lambda: [self.board_events.put({'event': 'task.updated'}) for _ in range(count)]
        reads, why = self.run_reader(come(3), come(1), come(0), come(0))
        self.assertEqual((reads, why), ([5, 5, 5, 605], ['the start', 'a board event', 'a board event',
                                                         'the interval']))
        with open(self.store.path('log.md')) as fh:
            self.assertEqual(fh.read().count('board event {"event": "task.updated"}'), 4)

    def test_the_end_of_a_story_leads_to_a_read(self):
        self.record('DEV-3', 'pr')
        others = [f'DEV-{n}' for n in range(4, 9)]
        reads, why = self.run_reader(lambda: self.record('DEV-3', 'merged'),
                                     lambda: [self.record(key, 'tasks') for key in others],
                                     lambda: [self.record(key, 'abandoned') for key in others], lambda: None)
        self.assertEqual((reads, why), ([5, 10, 610, 615], ['the start', 'a Story ended', 'the interval',
                                                            'a Story ended']))
        with open(self.store.path('log.md')) as fh:
            self.assertEqual([line.split(' UTC ')[1].strip() for line in fh if 'ended' in line], [
                'DEV-3 ended', 'the board is read: a Story ended', *(f'{key} ended' for key in others),
                'the board is read: a Story ended'])

    def test_a_clearing_that_waits_leads_to_a_read_when_it_can_go_on(self):
        with mock.patch('services.paca_receiver.board_reader.clearing_can_go_on',
                        side_effect=[False, False, True]) as can_go_on:
            reads, why = self.run_reader(lambda: 'answer', lambda: None, lambda: None)
        self.assertEqual((reads, why), ([5, 20, 620], ['the start', 'the clearing goes on', 'the interval']))
        self.assertEqual(can_go_on.call_args[0], (self.cfg, 'answer'))

    def test_a_read_that_fails_does_not_end_the_board_reader(self):
        def fail():
            raise RuntimeError('no luck')
        reads, _ = self.run_reader(fail, lambda: None)
        self.assertEqual(reads, [5, 605])
        with open(self.store.path('log.md')) as fh:
            self.assertIn("the board reader goes on after an error: RuntimeError('no luck')", fh.read())


class IncomingRequestHandlerTest(unittest.TestCase):
    def test_another_path_is_refused_before_the_body_is_read(self):
        handler = object.__new__(IncomingRequestHandler)     # without a socket
        handler.headers, handler.rfile, handler.reply = signed(b'{}'), mock.Mock(), mock.Mock()
        handler.rfile.read.side_effect = AssertionError('the body was read')
        handler.server = mock.Mock(webhook_path='/paca', start_path='/paca/start', start_secret=None)
        for handler.path in ('/other', '/paca/start'):
            handler.do_POST()
            handler.reply.assert_called_once_with(404, 'another path')
            handler.reply.reset_mock()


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
        store, board_events = Store(self.cfg, 'paca-receiver'), queue.Queue(waiting)
        server = IncomingRequestServer(self.cfg, store, board_events)
        with mock.patch('services.paca_receiver.board_reader.board_reader_loop', loop):
            start_board_reader(self.cfg, store, board_events)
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
                with open(os.path.join(self.cfg['state_dir'], 'paca-receiver', 'log.md')) as fh:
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
        self.assertEqual(os.listdir(self.cfg['state_dir']), ['paca-receiver'])
        self.assertEqual(os.listdir(os.path.join(self.cfg['state_dir'], 'paca-receiver')), ['log.md'])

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

    def test_the_answer_to_a_start_comes_before_the_connection_is_cut(self):
        go = threading.Event()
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
            self.assertEqual(self.send(body('task.updated'))[0], 200)
            self.assertEqual(done, [])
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
    PACA = {'url': 'http://127.0.0.1:1', 'key_file': '/nowhere', 'task_prefix': 'DEV',
            'members': {role: uid(300 + i) for i, role in enumerate(PACA_NAMES['members'])}}

    def run_it(self, project=PROJECT, **changes):
        """The receiver as a process, with the settings of this test."""
        with open(os.path.join(ROOT, 'workplace.json')) as fh:
            shared = json.load(fh)
        with open(os.path.join(self.dir, 'workplace.json'), 'w') as fh:
            json.dump({name: shared[name] for name in ('paca', 'paca_receiver', 'team', 'clones')}, fh)
        with open(os.path.join(self.dir, 'workplace.local.json'), 'w') as fh:
            json.dump({'paca': dict(self.PACA, project_id=project),
                       'paca_receiver': dict(self.cfg['paca_receiver'], port=self.port, **changes)}, fh)
        res = subprocess.Popen([sys.executable, os.path.join(ROOT, 'bin', 'devloop'), 'paca_receiver'], text=True,
                               env=dict(os.environ, DEVLOOP_KIT=self.dir), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(res.communicate)
        self.addCleanup(res.kill)
        return res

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
        self.log('paca-receiver started')
        self.assertEqual(self.send(body('task.created'))[0], 200)
        self.log('the pass failed (1 in a row): ', 'board event {')     # main() gave both the same queue
        self.assertEqual(self.send(body('webhook.test'))[0], 200)


if __name__ == '__main__':
    unittest.main()
