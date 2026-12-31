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
import tempfile
import time
import tomllib
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from shared.kit_folder import KIT_FOLDER as ROOT
from setup.update.toml_text import toml_text
from shared.settings import PACA_NAMES
from shared.why_program_ended import FILE_VARIABLE
from services.paca_receiver.conductor_messages import SENDER as RECEIVER_SENDER
from services.pr_watch.watch import SENDER as WATCH_SENDER
from tests.helpers.receiver import SECRET, certificate, settings
from tests.helpers.paca import PROJECT, uid
# The folder in services/: the folder in state/, what the log says after each start, why a second one ends, and the
# setting and the default of the name of its session.
PROGRAMS = {
    'paca_receiver': ('devloop-paca-receiver', 'devloop-paca-receiver started', 'Address already in use',
                      'DEVLOOP_PACA_RECEIVER_SESSION', 'devloop-paca-receiver'),
    'pr_watch': ('devloop-pr-watch', 'tick: ', 'another devloop-pr-watch is already running', 'DEVLOOP_WATCH_SESSION',
                 'devloop-pr-watch')}


@unittest.skipUnless(shutil.which('openssl'), 'needs openssl to make a certificate')
class ServicesTest(unittest.TestCase):
    def setUp(self):
        self.kit = Path(tempfile.mkdtemp(prefix='a kit '))
        self.addCleanup(shutil.rmtree, self.kit)
        for folder in ('bin', 'commands', 'services', 'shared'):
            shutil.copytree(ROOT / folder, self.kit / folder, ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy(ROOT / 'workplace.toml', self.kit)
        certificate(self.kit)
        (self.kit / 'secret_file').write_text(SECRET)
        (self.kit / 'secret_file').chmod(0o600)
        with socket.create_server(('127.0.0.1', 0)) as free:
            receiver = settings(self.kit, port=free.getsockname()[1])['paca_receiver']
        (self.kit / 'workplace.local.toml').write_text(toml_text({
            'paca': {'url': 'http://127.0.0.1:1', 'project_id': PROJECT, 'key_file': '/nowhere', 'task_prefix': 'DEV',
                     'members': {role: uid(300 + i) for i, role in enumerate(PACA_NAMES['members'])}},
            'paca_receiver': receiver}))
        self.env = {name: value for name, value in os.environ.items()
                    if not name.startswith(('DEVLOOP', 'CAO', 'TMUX'))}
        before = signal.signal(signal.SIGINT, signal.default_int_handler)   # else a test in the background passes on
        self.addCleanup(signal.signal, signal.SIGINT, before)               # that it is ignored

    def start(self, name, **env):
        """The program as its unit starts it."""
        [unit] = (self.kit / 'services' / name).glob('*.service')
        text = unit.read_text().replace('@KIT@', str(self.kit))     # as the sed line at its head does
        program = subprocess.Popen(shlex.split(re.search(r'(?m)^ExecStart=(.*)$', text)[1]), cwd='/',
                                   env={**self.env, **env}, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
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

    def test_each_program_has_one_name(self):
        """Of its folder in state/, its session, its unit, and as the sender of its messages."""
        shared = tomllib.loads((ROOT / 'workplace.toml').read_text())
        for name, table, sender in (('pr_watch', 'watch', WATCH_SENDER),
                                    ('paca_receiver', 'paca_receiver', RECEIVER_SENDER)):
            [unit] = (ROOT / 'services' / name).glob('*.service')
            folder, *_, session = PROGRAMS[name]
            self.assertEqual({folder, session, unit.stem, shared[table]['name'], sender}, {folder})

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
            note = self.kit / f'why {name} ended'
            for env in ({}, {FILE_VARIABLE: str(note)}):
                second = self.start(name, **env)
                out, err = second.communicate(timeout=20)
                self.assertEqual((second.returncode, out, err.count('\n')), (1, '', 1))
                self.assertIn(why, err)
                self.assertEqual(note.read_text() if note.exists() else None, err if env else None)

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_start_sh_finds_the_session_of_the_old_place_and_no_other(self):
        self.own_tmux()
        with ThreadPoolExecutor() as pool:
            list(pool.map(self.start_and_stop, PROGRAMS))

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_two_kits_beside_each_other(self):
        self.own_tmux()
        for name in PROGRAMS:
            self.addCleanup(shutil.rmtree, shutil.copytree(self.kit, f'{self.kit}-#Sé-{name}'))
        (self.kit / 'link').symlink_to(self.kit)
        with ThreadPoolExecutor() as pool:
            list(pool.map(self.beside_another_kit, PROGRAMS))

    def own_tmux(self):
        tmux = self.kit / 'own' / 'tmux'        # start.sh finds this one first: a server without the user's settings
        tmux.parent.mkdir()
        tmux.write_text('#!/bin/sh\nfor look in $FAILS; do case "$*" in *"$look"*) exit 1; esac; done\n'
                        f'exec {shutil.which("tmux")} -L test -f /dev/null "$@"\n')
        tmux.chmod(0o755)
        self.env.update(PATH=f"{tmux.parent}:{self.env['PATH']}", TMUX_TMPDIR=str(self.kit), LC_ALL='C')
        self.addCleanup(self.run_words, tmux, 'kill-server')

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
            self.run_words(tmux, 'new-session', '-d', '-s', other, '-c', self.kit, 'sleep 60')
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

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_start_sh_without_an_argument_starts_and_a_wrong_one_shows_its_usage(self):
        """Both read in one script, which has the name and the argument of the start.sh that was called."""
        self.own_tmux()
        for name, (folder, *_, default) in PROGRAMS.items():
            log = self.kit / 'state' / folder / 'log.md'
            log.parent.mkdir(parents=True)
            log.write_text('a line that only status shows\n')
            self.run_words(self.kit / 'own' / 'tmux', 'new-session', '-d', '-s', default, '-c', self.kit, 'sleep 60')
            start_sh = self.kit / 'services' / name / 'start.sh'
            self.assertEqual(self.run_words(start_sh), (0, f'RUNNING {default}\n'))
            self.assertEqual(self.run_words(start_sh, 'restart'), (2, f'usage: {start_sh} [start|status|stop]\n'))

    def beside_another_kit(self, name):
        """The program of the first kit runs, a stand-in; the second kit has the same names, and then its own."""
        *_, variable, default = PROGRAMS[name]
        table = {'pr_watch': 'watch'}.get(name, name)
        tmux, second = self.kit / 'own' / 'tmux', Path(f'{self.kit}-#Sé-{name}')
        settings = tomllib.loads((second / 'workplace.local.toml').read_text())

        def start_sh(word, kit=second, **env):
            return self.run_words(kit / 'services' / name / 'start.sh', word, **env)

        def sessions():
            return self.run_words(tmux, 'list-sessions', '-F', '#S')[1].splitlines()
        self.run_words(tmux, 'new-session', '-d', '-s', default, '-c', self.kit, 'sleep 60')
        self.assertEqual(start_sh('status', self.kit / 'link'), (0, f'RUNNING {default}\n'))
        for word in ('start', 'status', 'stop'):
            code, out = start_sh(word)
            self.assertEqual((code, out.splitlines()[0]), (1, f'OTHER_KIT {default} runs from {self.kit}, which is not '
                                                              'this kit: nothing was started or stopped'))
            self.assertIn(f' {table}.name in workplace.local.toml. ', out)
            for fails in ('display-message', 'has-session'):
                self.assertEqual(start_sh(word, FAILS=fails)[0], 1)
        self.assertEqual(start_sh('stop', FAILS='display-message has-session'), (0, f'NOT_RUNNING {default}\n'))
        self.assertIn(default, sessions())
        settings.setdefault(table, {})['name'] = f'my-{name}'       # what the hint says
        (second / 'workplace.local.toml').write_text(toml_text(settings))
        self.assertEqual(start_sh('start'), (0, f'STARTED my-{name}\n'))
        self.assertLessEqual({default, f'my-{name}'}, set(sessions()))
        self.assertEqual(start_sh('status', **{variable: 'x'})[1].splitlines()[0], 'STOPPED x')
        self.assertEqual(start_sh('stop'), (0, f'STOPPED my-{name}\n'))
        self.assertIn(default, sessions())


if __name__ == '__main__':
    unittest.main()
