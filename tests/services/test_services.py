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
from services.paca_receiver.handover import SENDER as RECEIVER_SENDER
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
            second = self.start(name)
            out, err = second.communicate(timeout=20)
            self.assertEqual((second.returncode, out, err.count('\n')), (1, '', 1))
            self.assertIn(why, err)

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
        mktemp, self.files = tmux.with_name('mktemp'), tmux.with_name('files')      # it notes what start.sh makes
        mktemp.write_text(f'#!/bin/sh\n{shutil.which("mktemp")} "$@" | tee -a "${{0%/*}}/files"\n')
        mktemp.chmod(0o755)
        self.files.touch()
        self.addCleanup(lambda: [path.unlink() for path in self.files_left()])
        self.env.update(PATH=f"{tmux.parent}:{self.env['PATH']}", TMUX_TMPDIR=str(self.kit), LC_ALL='C')
        self.addCleanup(self.run_words, tmux, 'kill-server')

    def files_left(self):
        return [path for path in map(Path, self.files.read_text().splitlines()) if path.exists()]

    def run_words(self, *words, **env):
        done = subprocess.run(words, cwd='/', env={**self.env, **env}, capture_output=True, text=True)
        return done.returncode, done.stdout

    def start_and_stop(self, name):
        _, line, why, setting, default = PROGRAMS[name]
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
        self.assertIn(why, out.partition('\n')[2])
        self.assertNotIn(f'{session}\n', self.run_words(tmux, 'list-sessions', '-F', '#S')[1])

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_a_failed_start_shows_the_last_lines_without_a_secret(self):
        self.own_tmux()
        # The token is made here, so that no file of the kit holds one. It has a color in it and is longer than a line
        # of the window, which is 80 wide.
        secret, why = 'x' * 70 + 'ghp_' + '\x1b[31m' + 'A1b2' * 9, 'the reason, in /home/' + 'someone/kit'
        self.stand_in(f'print(*range(1, 31), {secret!r}, sep="\\n")', f'raise SystemExit("\\x1b[1m" + {why!r})')
        code, out = self.run_words(*self.watch_start_sh('start', 'test-why'))
        self.assertEqual((code, out.splitlines()), (1, [
            'FAILED to start test-why: run bin/devloop pr_watch run to see why',
            *map(str, range(13, 31)), '(a line with a secret was left out)', why]))
        self.assertNotIn('test-why', self.run_words(self.kit / 'own' / 'tmux', 'list-sessions')[1])
        self.assertEqual(self.files_left(), [])

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_a_program_that_has_ended_does_not_run_while_its_start_waits(self):
        self.own_tmux()
        other_kit = Path(f'{self.kit}-other')
        self.addCleanup(shutil.rmtree, shutil.copytree(self.kit, other_kit))
        self.stand_in_that_waits('the first reason')
        first = self.start_in_background('test-early')
        self.wait_for_session('test-early', there=True)
        (self.kit / 'go on').touch()
        self.wait_for_session('test-early', there=False)
        for kit in (self.kit, other_kit):
            for word, answer in (('status', 'STOPPED'), ('stop', 'NOT_RUNNING')):
                self.assertEqual(self.run_words(*self.watch_start_sh(word, 'test-early', kit)),
                                 (0, f'{answer} test-early\n'))
        self.stand_in_that_waits('another reason')
        second = self.start_in_background('test-early')
        self.assertIsNone(first.poll(), 'the first start waited until here')
        failed = 'FAILED to start test-early: run bin/devloop pr_watch run to see why\n'
        self.assertEqual((first.communicate()[0], first.returncode), (failed + 'the first reason\n', 1))
        self.assertEqual((second.communicate()[0], second.returncode), (failed + 'another reason\n', 1))

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_a_start_leaves_the_session_of_a_later_start_alone(self):
        """The first one is stopped while its start waits, and the name is used again."""
        self.own_tmux()
        self.stand_in_that_waits('the first reason')
        first = self.start_in_background('test-again')
        self.wait_for_session('test-again', there=True)
        self.assertEqual(self.run_words(*self.watch_start_sh('stop', 'test-again')), (0, 'STOPPED test-again\n'))
        time.sleep(0.7)     # no session is left, so the tmux server ends, and the next one gives the same pane id again
        self.stand_in_that_waits('another reason')
        second = self.start_in_background('test-again')
        first.communicate()
        self.assertIsNone(second.poll(), 'the later start waits still')
        self.assertEqual(self.run_words(*self.watch_start_sh('status', 'test-again')), (0, 'RUNNING test-again\n'))
        (self.kit / 'go on').touch()
        self.assertEqual((second.communicate()[0].splitlines()[1:], second.returncode), (['another reason'], 1))

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_after_a_good_start_the_session_ends_with_its_program(self):
        self.own_tmux()
        self.assertEqual(self.run_words(*self.watch_start_sh('start', 'test-end')), (0, 'STARTED test-end\n'))
        copied, process = self.run_words(self.kit / 'own' / 'tmux', 'list-panes', '-t', '=test-end:',
                                         '-F', '#{pane_pipe} #{pane_pid}')[1].split()
        self.assertEqual((copied, self.files_left()), ('0', []))
        os.kill(int(process), signal.SIGTERM)
        self.wait_for_session('test-end', there=False)

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_a_start_answers_the_same_whatever_its_copy_meets(self):
        self.own_tmux()
        fails = {}
        for tool in ('mktemp', 'rm'):
            path = self.kit / f'no {tool}' / tool
            path.parent.mkdir()
            path.write_text('#!/bin/sh\nexit 3\n')
            path.chmod(0o755)
            fails[tool] = {'PATH': f"{path.parent}:{self.env['PATH']}"}
        self.stand_in('raise SystemExit("the reason")')
        starts = {'test-no-file': (fails['mktemp'], []), 'test-no-rm': (fails['rm'], ['the reason']),
                  'test.dot': ({}, []), "test it's": ({}, ['the reason']),
                  'test-folder': ({'TMPDIR': '/nowhere'}, ['the reason'])}
        with ThreadPoolExecutor() as pool:
            answers = pool.map(lambda name: self.run_words(*self.watch_start_sh('start', name), **starts[name][0]),
                               starts)
            for (name, (_, why)), (code, out) in zip(starts.items(), answers):
                self.assertEqual((code, out.splitlines()), (1, [
                    f'FAILED to start {name}: run bin/devloop pr_watch run to see why', *why]))
        self.stand_in_that_waits('the reason')
        with ThreadPoolExecutor() as pool:
            answers = pool.map(lambda tool: self.run_words(*self.watch_start_sh('start', tool), **fails[tool]), fails)
            self.assertEqual(list(answers), [(0, 'STARTED mktemp\n'), (0, 'STARTED rm\n')])
        pipes = self.run_words(self.kit / 'own' / 'tmux', 'list-panes', '-a', '-F', '#{pane_pipe}')[1]
        self.assertEqual(pipes, '0\n0\n')

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_a_start_leaves_what_the_user_has_in_tmux_alone(self):
        """Each case has a tmux server of its own. The user's logger gets what the program writes after the start, no
        other pane has a pipe then, and what a pane of the user's shows is never the reason of a failed start."""
        self.own_tmux()
        self.stand_in_that_waits('the later line')
        tmux, logger = self.kit / 'own' / 'tmux', 'cat >> "$TMUX_TMPDIR/log"'
        new_session = 'set-hook', '-g', 'after-new-session'
        cases = {'a pane': (*new_session, "split-window -b 'sleep 60'"),
                 'a pane that ends': (*new_session, "split-window -b 'echo no reason; sleep 1'"),
                 'a window that ends': (*new_session, "new-window -b 'echo no reason; sleep 1'"),
                 'a window that stays': ('set-option', '-g', 'remain-on-exit', 'on'),
                 'a logger': (*new_session, f"pipe-pane '{logger}'"),
                 'a late logger': ('set-hook', '-g', 'session-created', f"pipe-pane -o '{logger}'"),
                 'a late logger of windows': ('set-hook', '-g', 'window-linked', f"pipe-pane -o '{logger}'"),
                 'a logger during the wait': ()}
        servers = {case: {'TMUX_TMPDIR': str(self.kit / case)} for case in cases}
        for case, server in servers.items():
            (self.kit / case).mkdir()
            self.addCleanup(self.run_words, tmux, 'kill-server', **server)
            self.run_words(tmux, 'new-session', '-d', '-s', 'other', 'sleep 60', **server)
            if cases[case]:
                self.run_words(tmux, *cases[case], **server)
        for case in ('a pane that ends', 'a window that ends', 'a window that stays'):
            (self.kit / case / 'go on').touch()                     # so the program ends at once
        starts = {case: self.start_in_background('test', **server) for case, server in servers.items()}
        self.wait_for_session('test', there=True, **servers['a logger during the wait'])
        self.run_words(tmux, 'pipe-pane', '-t', '=test:', logger, **servers['a logger during the wait'])
        failed = 'FAILED to start test: run bin/devloop pr_watch run to see why\n'
        for case, server in servers.items():
            self.assertEqual((case, starts[case].communicate()[0]),
                             (case, failed if case.endswith('that ends') else 'STARTED test\n'))
            pipes = self.run_words(tmux, 'list-panes', '-a', '-F', '#{pane_pipe}', **server)[1].split()
            self.assertEqual((case, pipes.count('1')), (case, 1 if 'logger' in case else 0))
            (self.kit / case / 'go on').touch()
            if 'logger' in case:
                log = self.kit / case / 'log'
                self.wait_until(f'{case}: it has the later line', lambda: 'the later line' in log.read_text())
        self.assertEqual(self.files_left(), [])

    def stand_in(self, *lines):
        """Puts a program of these lines in the place of devloop-pr-watch."""
        text = ''.join(f'    {line}\n' for line in lines)
        (self.kit / 'services' / 'pr_watch' / 'watch.py').write_text(f'def main():\n{text}')

    def stand_in_that_waits(self, reason):
        """It ends with this reason as soon as there is a file `go on` in the folder of its tmux server: most are in the
        kit."""
        self.stand_in('import os, pathlib, time',
                      'while not pathlib.Path(os.environ["TMUX_TMPDIR"], "go on").exists():',
                      '    time.sleep(0.02)', f'raise SystemExit({reason!r})')

    def watch_start_sh(self, word, session, kit=None):
        return 'env', f'DEVLOOP_WATCH_SESSION={session}', (kit or self.kit) / 'services' / 'pr_watch' / 'start.sh', word

    def start_in_background(self, session, **env):
        start = subprocess.Popen(self.watch_start_sh('start', session), cwd='/', env={**self.env, **env}, text=True,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(start.communicate)
        self.addCleanup(start.kill)
        return start

    def wait_for_session(self, session, there, **env):
        words = self.kit / 'own' / 'tmux', 'has-session', '-t', f'={session}'
        self.wait_until(f'{session}: there is {"a" if there else "no"} session',
                        lambda: (self.run_words(*words, **env)[0] == 0) == there)

    def wait_until(self, what, is_so):
        for _ in range(500):
            if is_so():
                return
            time.sleep(0.01)
        self.fail(f'not so after 5 seconds: {what}')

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
