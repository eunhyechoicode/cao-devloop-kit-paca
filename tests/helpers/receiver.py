"""Stands in for the receiver that runs: its passes over the board, its settings, its certificate and its secrets,
and the requests that it gets."""
import hashlib
import hmac
import json
import os
import subprocess
import tomllib
from datetime import timedelta
from unittest import mock

from shared.kit_folder import KIT_FOLDER as ROOT
from services.paca_receiver.handover import read_board_and_hand_over
from services.paca_receiver.follow_up_claim import is_overdue  # noqa: F401 - its utcnow is patched here
from services.paca_receiver.last_pass import write_last_pass  # noqa: F401 - and so is this one
from shared.clock import utcnow
from shared.store import Store
from shared.story.claims import Claims
from tests.helpers.cao import Cao
from tests.helpers.github import GitHub
from tests.helpers.paca import CONDUCTOR, DANA, HELPER, PROJECT, PacaCase, story, task, uid

SECRET = 'the-shared-secret'
START_SECRET = 'the-secret-of-the-start'
TEXT = 'Please start with the login page.'
PACA_KEY = 'paca-key-of-the-conductor'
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
    return {'state_dir': os.path.join(folder, 'state'), 'paca': {'project_id': PROJECT, 'accounts': {'analyst': ''}},
            'paca_receiver': dict({
                'address': '127.0.0.1', 'port': 0, 'path': '/paca', 'max_body_bytes': 5000, 'max_age_seconds': 300,
                'read_interval_seconds': 600, 'open_within_seconds': 900, 'listen_on_every_interface': False,
                'read_error_limit': 3, 'start_secret_file': '', 'name': 'devloop-paca-receiver',
                **{name: os.path.join(folder, name) for name in ('cert_file', 'key_file', 'secret_file')}}, **changes)}


class SettingsStay:
    """Stands in for the SettingsReader of a receiver whose settings nobody saves; a test may set others."""

    def __init__(self, cfg):
        self.last_good = cfg

    def settings_for_this_round(self):
        return self.last_good


class Killed(BaseException):
    """The receiver is stopped at this point."""


class Passes:
    """Passes for a test case with a stand-in of Paca (`server`), of GitHub (`gh`) and a `cfg`; test_notices.py uses
    them too. The clearing before a Story is done already; tests/commands/test_clearing.py has the real one."""
    take_next_clearing_step = staticmethod(lambda *args: '')

    def setUp(self):
        super().setUp()
        self.cfg.setdefault('paca_receiver', {'open_within_seconds': 900, 'read_error_limit': 3})
        self.cfg.setdefault('watch', {'remind_seconds': 3600})
        self.store, self.cao, self.alerts, self.taken = Store(self.cfg, 'devloop-paca-receiver'), Cao(), [], True
        self.cfg['kit'] = self.cfg['state_dir']
        with open(os.path.join(self.cfg['state_dir'], 'team.json'), 'w') as fh:
            json.dump({'session': 'devloop', 'roles': {'conductor': {'id': 'c1'}}}, fh)

    def pause(self, paused):
        self.cfg['paused'] = paused

    def look(self):
        """One pass, and what it says that a clearing waits for."""
        def notify(cfg, store, title, body):
            self.alerts.append(f'{title}: {body}')
            if isinstance(self.taken, Exception):
                raise self.taken
            return self.taken
        with mock.patch('services.paca_receiver.handover.GitHubApp', lambda cfg: self.gh), \
                mock.patch('services.paca_receiver.handover.Cao', lambda cfg: self.cao), \
                mock.patch('services.paca_receiver.handover.take_next_clearing_step', self.take_next_clearing_step):
            return read_board_and_hand_over(self.cfg, self.store, notify)

    def look_later(self, minutes):
        """One pass so many minutes from now, for all that compares or writes a time in it."""
        def later():
            return utcnow() + timedelta(minutes=minutes)
        with mock.patch('services.paca_receiver.follow_up_claim.utcnow', later), \
                mock.patch('services.paca_receiver.handover.utcnow', later), \
                mock.patch('services.paca_receiver.last_pass.utcnow', later):
            return self.look()

    def handed(self):
        """The Stories in the conductor's inbox, the first one first."""
        return [m['message'].splitlines()[0].partition('story=')[2] for m in reversed(self.cao.messages)]

    def claims(self):
        return [(row['story'], row['state']) for row in Claims(self.cfg).all()]

    def told(self, *words):
        """The alerts since the last call are these, each with its words."""
        self.assertEqual(len(self.alerts), len(words), self.alerts)
        for alert, part in zip(self.alerts, words):
            self.assertIn(part, alert)
        self.alerts.clear()


class BoardCase(PacaCase):
    """A board with one Story that may start, DEV-8; the tests of the hand-over use it too."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(ROOT, 'workplace.toml'), 'rb') as fh:
            paca = tomllib.load(fh)['paca']
        self.cfg = {'paca': dict(paca, **self.board('DEV', 8)), 'state_dir': os.path.join(self.dir, 'state')}
        self.gh = GitHub()

    def stories(self, *numbers, importance=0):
        """Waiting Stories that may start, instead of those on the board."""
        self.server.tasks = [task(n, 'Story', 'Todo', [CONDUCTOR], importance) for n in numbers]

    def blocks(self, *pairs):
        self.server.links = [(uid(100 + blocker), uid(100 + blocked), 'blocks') for blocker, blocked in pairs]

    def record(self, key, state, story_id=None):
        os.makedirs(os.path.join(self.cfg['state_dir'], 'stories'), exist_ok=True)
        with open(os.path.join(self.cfg['state_dir'], 'stories', key + '.json'), 'w') as fh:
            json.dump({'story': key, 'state': state, 'story_id': story_id}, fh)


class DraftCase(PacaCase):
    """A board with one draft of the Analyst that may be started, DEV-20."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(ROOT, 'workplace.toml'), 'rb') as fh:
            shared = tomllib.load(fh)['paca']
        self.conf = self.cfg['paca']
        self.conf.update(statuses=shared['statuses'], types=shared['types'], members={'conductor': CONDUCTOR},
                         accounts={'analyst': uid(44)})     # the account of HELPER
        self.draft = dict(task(20, 'Story', 'Refinement'), reporter_id=HELPER, description=story())
        self.server.tasks.append(self.draft)
