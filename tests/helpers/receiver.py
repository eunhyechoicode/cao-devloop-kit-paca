"""Stands in for the receiver that runs: its passes over the board, its settings, its certificate and its secrets."""
import json
import os
import subprocess
from datetime import timedelta
from unittest import mock

from shared.kit_folder import KIT_FOLDER as ROOT
from services.paca_receiver.handover import read_board_and_hand_over
from shared.clock import utcnow
from shared.store import Store
from shared.story.records import Claims
from tests.helpers.cao import Cao
from tests.helpers.github import GitHub
from tests.helpers.paca import CONDUCTOR, PROJECT, PacaCase, task, uid

SECRET = 'the-shared-secret'
START_SECRET = 'the-secret-of-the-start'


def certificate(folder):
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=localhost',
                    '-addext', 'subjectAltName=IP:127.0.0.1', '-keyout', os.path.join(folder, 'key_file'),
                    '-out', os.path.join(folder, 'cert_file')], check=True, capture_output=True)


def settings(folder, **changes):
    return {'state_dir': os.path.join(folder, 'state'), 'paca': {'project_id': PROJECT}, 'paca_receiver': dict({
        'address': '127.0.0.1', 'port': 0, 'path': '/paca', 'max_body_bytes': 5000, 'max_age_seconds': 300,
        'read_interval_seconds': 600, 'open_within_seconds': 900,
        **{name: os.path.join(folder, name) for name in ('cert_file', 'key_file', 'secret_file')}}, **changes)}


class Killed(BaseException):
    """The receiver is stopped at this point."""


class Passes:
    """Passes for a test case with a stand-in of Paca (`server`), of GitHub (`gh`) and a `cfg`; test_notices.py uses
    them too. The clearing before a Story is done already; tests/commands/test_clearing.py has the real one."""
    take_next_clearing_step = staticmethod(lambda *args: '')

    def setUp(self):
        super().setUp()
        self.cfg['paca_receiver'] = {'open_within_seconds': 900}
        self.store, self.cao, self.alerts, self.taken = Store(self.cfg, 'paca-receiver'), Cao(), [], True
        self.cfg['kit'] = self.cfg['state_dir']
        self.pause(False)
        with open(os.path.join(self.cfg['state_dir'], 'team.json'), 'w') as fh:
            json.dump({'session': 'devloop', 'roles': {'conductor': {'id': 'c1'}}}, fh)

    def pause(self, paused):
        with open(os.path.join(self.cfg['kit'], 'workplace.json'), 'w') as fh:
            json.dump({'paused': paused}, fh)

    def look(self):
        """One pass, and what it says that a clearing waits for."""
        def notify(cfg, store, title, body):
            self.alerts.append(f'{title}: {body}')
            return self.taken
        with mock.patch('services.paca_receiver.handover.GitHubApp', lambda cfg: self.gh), \
                mock.patch('services.paca_receiver.handover.Cao', lambda cfg: self.cao), \
                mock.patch('services.paca_receiver.handover.take_next_clearing_step', self.take_next_clearing_step):
            return read_board_and_hand_over(self.cfg, self.store, notify)

    def look_later(self, minutes):
        with mock.patch('services.paca_receiver.handover.utcnow', lambda: utcnow() + timedelta(minutes=minutes)):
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
        with open(os.path.join(ROOT, 'workplace.json')) as fh:
            paca = json.load(fh)['paca']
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
