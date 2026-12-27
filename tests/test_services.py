"""The programs of services/ as they run: started with the words of their units, ended by a signal, and started and
stopped by start.sh. They stand in a kit that is made here, where they reach no Paca, no GitHub and no CAO, and tmux is
one of the test's own."""
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from commands.workplace import PACA_NAMES  # noqa: E402
from test_paca_api import uid  # noqa: E402
from test_paca_receiver import PROJECT, SECRET, certificate, settings  # noqa: E402
# The folder in services/: the folder in state/, what the log says after each start, why a second one ends, and the
# setting and the default of the name of its session.
PROGRAMS = {
    'paca_receiver': ('paca-receiver', 'paca-receiver started', 'Address already in use',
                      'DEVLOOP_PACA_RECEIVER_SESSION', 'devloop-paca-receiver'),
    'pr_watch': ('watch', 'tick: ', 'another pr-watch is already running', 'DEVLOOP_WATCH_SESSION', 'devloop-watch')}


@unittest.skipUnless(shutil.which('openssl'), 'needs openssl to make a certificate')
class ServicesTest(unittest.TestCase):
    def setUp(self):
        self.kit = Path(tempfile.mkdtemp(prefix='a kit '))
        self.addCleanup(shutil.rmtree, self.kit)
        for folder in ('bin', 'commands', 'services', 'shared'):
            shutil.copytree(ROOT / folder, self.kit / folder, ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy(ROOT / 'workplace.json', self.kit)
        certificate(self.kit)
        (self.kit / 'secret_file').write_text(SECRET)
        (self.kit / 'secret_file').chmod(0o600)
        with socket.create_server(('127.0.0.1', 0)) as free:
            receiver = settings(self.kit, port=free.getsockname()[1])['paca_receiver']
        (self.kit / 'workplace.local.json').write_text(json.dumps({
            'paca': {'url': 'http://127.0.0.1:1', 'project_id': PROJECT, 'key_file': '/nowhere', 'task_prefix': 'DEV',
                     'members': {role: uid(300 + i) for i, role in enumerate(PACA_NAMES['members'])}},
            'paca_receiver': receiver}))
        self.env = {name: value for name, value in os.environ.items()
                    if not name.startswith(('DEVLOOP', 'CAO', 'TMUX'))}
        before = signal.signal(signal.SIGINT, signal.default_int_handler)   # else a test in the background passes on
        self.addCleanup(signal.signal, signal.SIGINT, before)               # that it is ignored

    def start(self, name):
        """The program as its unit starts it."""
        [unit] = (self.kit / 'services' / name).glob('*.service')
        text = unit.read_text().replace('@KIT@', str(self.kit))     # as the sed line at its head does
        program = subprocess.Popen(shlex.split(re.search(r'(?m)^ExecStart=(.*)$', text)[1]), cwd='/', env=self.env,
                                   text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(program.communicate)
        self.addCleanup(program.kill)
        return program

    def wait_for_start(self, name, number, files=0):
        """Until the log has the line of so many starts, and state/ so many files of JSON."""
        folder, line, *_ = PROGRAMS[name]
        state = self.kit / 'state' / folder
        for _ in range(1000):
            starts = (state / 'log.md').read_text().count(line) if (state / 'log.md').exists() else 0
            if starts == number and len(list(state.glob('*.json'))) >= files:
                return
            time.sleep(0.02)
        self.fail(f'{name}: no start {number}, or not {files} files')

    def test_a_signal_ends_a_program_and_it_can_start_again(self):
        """tmux kill-session, a stop by systemd and Ctrl-C send these. No program catches one."""
        for name, (folder, _, why, *_) in PROGRAMS.items():
            for number, sent in enumerate((signal.SIGHUP, signal.SIGTERM, signal.SIGINT), 1):
                program, state = self.start(name), self.kit / 'state' / folder
                self.wait_for_start(name, number, files=1)
                program.send_signal(sent)
                self.assertEqual((name, program.communicate(timeout=20)[0], program.returncode), (name, '', -sent))
                self.assertTrue((state / 'log.md').read_text().endswith('\n'))
                for path in state.glob('*.json'):
                    json.loads(path.read_text())
            self.start(name)
            self.wait_for_start(name, 4)
            second = self.start(name)
            out, err = second.communicate(timeout=20)
            self.assertEqual((second.returncode, out, err.count('\n')), (1, '', 1))
            self.assertIn(why, err)

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_start_sh_finds_the_session_of_the_old_place_and_no_other(self):
        tmux = self.kit / 'own' / 'tmux'        # start.sh finds this one first: a server without the user's settings
        tmux.parent.mkdir()
        tmux.write_text(f'#!/bin/sh\nexec {shutil.which("tmux")} -L test -f /dev/null "$@"\n')
        tmux.chmod(0o755)
        self.env.update(PATH=f"{tmux.parent}:{self.env['PATH']}", TMUX_TMPDIR=str(self.kit))
        self.addCleanup(self.run_words, tmux, 'kill-server')
        with ThreadPoolExecutor() as pool:
            list(pool.map(self.start_and_stop, PROGRAMS))

    def run_words(self, *words, **env):
        done = subprocess.run(words, cwd='/', env={**self.env, **env}, capture_output=True, text=True)
        return done.returncode, done.stdout

    def start_and_stop(self, name):
        _, line, _, setting, default = PROGRAMS[name]
        session, tmux = f'test-{name}', self.kit / 'own' / 'tmux'

        def start_sh(word, **env):
            return self.run_words(self.kit / 'services' / name / 'start.sh', word, **{setting: session, **env})
        self.assertIn(f'STOPPED {default}\n', start_sh('status', **{setting: ''}))
        for other in (session, session + '-2'):     # as the old place did, with a stand-in for the program
            self.run_words(tmux, 'new-session', '-d', '-s', other, 'sleep 60')
        self.assertEqual(start_sh('start'), (0, f'RUNNING {session}\n'))
        self.assertEqual(start_sh('stop'), (0, f'STOPPED {session}\n'))
        self.assertEqual(start_sh('stop'), (0, f'NOT_RUNNING {session}\n'))
        self.assertIn(f'{session}-2\n', self.run_words(tmux, 'list-sessions', '-F', '#S')[1])
        self.assertEqual(start_sh('start'), (0, f'STARTED {session}\n'))
        self.wait_for_start(name, 1)
        code, out = start_sh('status')
        self.assertEqual((code, out.splitlines()[0], line in out), (0, f'RUNNING {session}', True))
        self.assertEqual(start_sh('stop'), (0, f'STOPPED {session}\n'))
        self.start(name)                            # the first one is gone, so this one can start
        self.wait_for_start(name, 2)
        code, out = start_sh('start')
        self.assertEqual((code, out[:out.find(session)]), (1, 'FAILED to start '))


if __name__ == '__main__':
    unittest.main()
