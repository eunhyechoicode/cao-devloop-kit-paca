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
from contextlib import suppress
from pathlib import Path

from shared.kit_folder import KIT_FOLDER as ROOT
from setup.update.toml_text import toml_text
from shared.settings import PACA_NAMES, with_names_from_team_name
from shared.why_program_ended import FILE_VARIABLE
from services.paca_receiver.conductor_messages import SENDER as RECEIVER_SENDER
from services.pr_watch.watch import SENDER as WATCH_SENDER
from tests.helpers.receiver import SECRET, certificate, settings
from tests.helpers.paca import PROJECT, uid
# The folder in services/: the folder in state/, what the log says after each start, why a second one ends, and the
# setting and the default of the name of its session.
PROGRAMS = {
    'paca_receiver': ('devloop-paca-receiver', 'devloop-paca-receiver started',
                      'another devloop-paca-receiver is already running',
                      'DEVLOOP_PACA_RECEIVER_SESSION', 'devloop-paca-receiver'),
    'pr_watch': ('devloop-pr-watch', 'tick: ', 'another devloop-pr-watch is already running', 'DEVLOOP_WATCH_SESSION',
                 'devloop-pr-watch')}
# Runs its arguments, a tmux that makes a session, and says a second late which one. As tmux itself does, it takes a
# hang-up also when it was started with that signal ignored; a shell cannot.
SAY_IT_LATE = '''import signal, subprocess, sys, time
signal.signal(signal.SIGHUP, signal.SIG_DFL)
made = subprocess.check_output(sys.argv[1:], text=True)
time.sleep(1)
print(made, end="")'''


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
        shared = with_names_from_team_name(tomllib.loads((ROOT / 'workplace.toml').read_text()))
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
        real = f'{shutil.which("tmux")} -L test -f /dev/null "$@"'
        tmux.write_text('#!/bin/sh\nfor look in $FAILS; do case "$*" in *"$look"*) exit 1; esac; done\n'
                        f'case "$SAYS_LATE$1" in yesnew-session) exec python3 -c \'{SAY_IT_LATE}\' {real}; esac\n'
                        f'exec {real}\n')
        tmux.chmod(0o755)
        temporary = self.kit / "start.sh's own"
        temporary.mkdir()
        self.env.update(PATH=f"{tmux.parent}:{self.env['PATH']}", TMUX_TMPDIR=str(self.kit), LC_ALL='C',
                        TMPDIR=str(temporary))
        self.addCleanup(lambda: self.assertEqual(os.listdir(temporary), []))    # whatever the test has started
        self.addCleanup(self.run_words, tmux, 'kill-server')

    def sessions(self):
        return self.run_words(self.kit / 'own' / 'tmux', 'list-sessions', '-F', '#S')[1].splitlines()

    def wait_until(self, holds, what):
        for _ in range(1000):
            if holds():
                return
            time.sleep(0.02)
        self.fail(f'not in 20 seconds: {what}')

    def run_words(self, *words, **env):
        done = subprocess.run(words, cwd='/', env={**self.env, **env}, capture_output=True, text=True)
        return done.returncode, done.stdout

    def start_and_stop(self, name):
        _, line, why, setting, default = PROGRAMS[name]
        session, tmux = f'test-{name}', self.kit / 'own' / 'tmux'

        def start_sh(word, **env):
            return self.run_words(self.kit / 'services' / name / 'start.sh', word, **{setting: session, **env})
        self.assertEqual(start_sh('status', **{setting: ''})[1].splitlines()[0], f'STOPPED {default}')
        for other in (session, session + '-2'):     # as the old place did, with a stand-in for the program
            self.run_words(tmux, 'new-session', '-d', '-s', other, '-c', self.kit, 'sleep 60')
        self.assertEqual(start_sh('start'), (0, f'RUNNING {session}\n'))
        self.assertEqual(start_sh('stop'), (0, f'STOPPED {session}\n'))
        self.assertEqual(start_sh('stop'), (0, f'NOT_RUNNING {session}\n'))
        self.assertIn(f'{session}-2\n', self.run_words(tmux, 'list-sessions', '-F', '#S')[1])
        code, out = start_sh('start')
        self.assertEqual((code, out.splitlines()[0]), (0, f'STARTED {session}'))
        self.wait_for_start(name, 1)
        code, out = start_sh('status')
        self.assertEqual((code, out.splitlines()[0], line in out), (0, f'RUNNING {session}', True))
        self.assertEqual(start_sh('stop'), (0, f'STOPPED {session}\n'))
        code, out = start_sh('status')
        self.assertRegex(out, rf'^STOPPED {session}\nPROGRAM {default} does not run: a person stopped it at ')
        self.start(name)                            # the first one is gone, so this one can start
        self.wait_for_start(name, 2)
        code, out = start_sh('status')              # no session has it, as with a unit
        self.assertRegex(out, rf'^RUNNING {session}\nPROGRAM {default} runs: its last heartbeat is \d+ seconds old\n')
        self.split_each_new_session()
        code, out = start_sh('start')
        self.assertEqual((code, session in self.sessions()), (1, False))
        self.assertRegex(out, rf'^FAILED to start {session}: run bin/devloop {name}( run)? to see why\n.*{why}.*\n$')

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_a_start_says_when_the_other_program_does_not_run_and_ends_as_before(self):
        self.own_tmux()
        start = self.start_sh('pr_watch', 'first')
        other = 'PROGRAM devloop-paca-receiver was never started. services/paca_receiver/start.sh starts it\n'
        self.assertEqual((start.communicate(timeout=20)[0], start.returncode), (f'STARTED first\n{other}', 0))
        self.wait_for_start('pr_watch', 1)
        start = self.start_sh('paca_receiver', 'second')
        self.assertEqual((start.communicate(timeout=20)[0], start.returncode), ('STARTED second\n', 0))
        for name in ('first', 'second'):
            self.run_words(self.kit / 'own' / 'tmux', 'kill-session', '-t', f'={name}')
        start = self.start_sh('pr_watch', 'third')
        self.assertEqual(start.stdout.readline(), 'STARTED third\n')
        start.stdout.close()                        # nobody reads the line about the other one
        self.assertEqual((start.wait(timeout=20), self.sessions()), (0, ['third']))

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_only_a_stop_by_a_person_leaves_a_mark_and_the_next_start_removes_it(self):
        self.own_tmux()
        with ThreadPoolExecutor() as pool:
            list(pool.map(self.stop_and_look_for_the_mark, PROGRAMS))

    def stop_and_look_for_the_mark(self, name):
        folder, *_, setting, _ = PROGRAMS[name]
        session, tmux = f'test-{name}', self.kit / 'own' / 'tmux'
        mark = self.kit / 'state' / folder / 'stopped_by_person'

        def start_sh(word, answer):
            """What start.sh answers begins so. Returns whether the mark is there then."""
            out = self.run_words(self.kit / 'services' / name / 'start.sh', word, **{setting: session})[1]
            self.assertEqual(out.split(maxsplit=1)[0], answer)
            return mark.exists()

        def stand_in(runs_from):
            self.run_words(tmux, 'new-session', '-d', '-s', session, '-c', runs_from, 'sleep 60')
        self.assertFalse(start_sh('stop', 'NOT_RUNNING'))
        stand_in(self.kit)
        self.assertFalse(mark.parent.exists())
        self.assertTrue(start_sh('stop', 'STOPPED'))
        self.assertTrue(start_sh('stop', 'NOT_RUNNING'))
        stand_in('/')
        self.assertTrue(start_sh('start', 'OTHER_KIT'))
        self.run_words(tmux, 'kill-session', '-t', f'={session}')
        self.assertFalse(start_sh('start', 'STARTED'))
        self.run_words(tmux, 'kill-session', '-t', f'={session}')       # it is killed
        self.assertFalse(start_sh('stop', 'NOT_RUNNING'))
        for program in (self.kit / 'services' / name).glob('*.py'):
            program.write_text('import no_such_module\n')
        mark.touch()
        self.assertFalse(start_sh('start', 'FAILED'))

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_a_stop_whose_answer_nobody_reads_leaves_the_mark_too(self):
        self.own_tmux()
        tmux = self.kit / 'own' / 'tmux'
        self.run_words(tmux, 'new-session', '-d', '-s', 'before', 'sleep 60')
        for name, (folder, *_, setting, _) in PROGRAMS.items():
            self.run_words(tmux, 'new-session', '-d', '-s', f'test-{name}', '-c', self.kit, 'sleep 60')
            read, write = os.pipe()
            os.close(read)
            with open(write, 'w') as nobody_reads:
                subprocess.run([self.kit / 'services' / name / 'start.sh', 'stop'], cwd='/', stdout=nobody_reads,
                               env={**self.env, setting: f'test-{name}'})
            self.assertEqual(self.sessions(), ['before'])
            self.assertTrue((self.kit / 'state' / folder / 'stopped_by_person').exists())

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_a_crash_at_the_start_is_shown_and_its_kept_pane_removed(self):
        self.own_tmux()
        tmux = self.kit / 'own' / 'tmux'
        self.run_words(tmux, 'new-session', '-d', '-s', 'before', 'sleep 60')
        self.run_words(tmux, 'set-option', '-g', 'remain-on-exit', 'on')        # as a person may have it, and so the
        self.split_each_new_session()                                           # relative TMPDIR, here from /
        self.replace_pr_watch("mode = os.stat(os.path.dirname(os.environ['DEVLOOP_WHY_PROGRAM_ENDED_FILE'])).st_mode",
                              "raise ValueError(f'{mode:o}\\nthe key ghs_{30 * \"A\"} is wrong\\nafter')")
        code, out = self.run_words(self.kit / 'services' / 'pr_watch' / 'start.sh', TMPDIR=self.env['TMPDIR'][1:])
        lines = out.splitlines()
        self.assertEqual((code, lines[:2]), (1, [
            'FAILED to start devloop-pr-watch: run bin/devloop pr_watch run to see why',
            'Traceback (most recent call last):']))
        self.assertEqual(lines[-2:], ['ValueError: 40700', 'after'])
        self.assertEqual(self.sessions(), ['before'])

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_a_failed_start_without_a_note_shows_its_line_alone_and_ends_no_session_of_a_new_server(self):
        """The tmux server ends with its last session, and the next one gives the same id again."""
        self.own_tmux()
        imported = self.kit / 'imported'
        (self.kit / 'services' / 'paca_receiver' / 'receiver.py').write_text(
            f'open({str(imported)!r}, "w").close()\nimport no_such_module\n')
        start = self.start_sh('paca_receiver', 'devloop-paca-receiver')
        self.wait_until(lambda: imported.exists() and not self.sessions(), 'the first server has ended')
        self.assertEqual(self.run_words(self.kit / 'own' / 'tmux', 'new-session', '-d', '-P', '-F', '#{session_id}',
                                        '-s', 'new', 'sleep 60'), (0, '$0\n'))
        self.assertEqual((start.communicate(timeout=20)[0], start.returncode), (
            'FAILED to start devloop-paca-receiver: run bin/devloop paca_receiver to see why\n', 1))
        self.assertEqual(self.sessions(), ['new'])

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_a_start_that_a_signal_ends_takes_only_its_own_session_along(self):
        self.own_tmux()
        tmux, log, crash = self.kit / 'own' / 'tmux', self.kit / 'log', self.kit / 'crash'
        self.replace_pr_watch(f'while not os.path.exists({str(crash)!r}):', "    print('a line', flush=True)",
                              '    time.sleep(0.05)', "raise ValueError('after STARTED')")
        (self.kit / 'services' / 'paca_receiver' / 'receiver.py').write_text('import no_such_module\n')
        self.run_words(tmux, 'new-session', '-d', '-s', 'before', 'sleep 60')
        stays = self.start_sh('pr_watch', 'stays')
        self.wait_until(lambda: 'stays' in self.sessions(), 'the session of the start that no signal ends')
        self.run_words(tmux, 'pipe-pane', '-t', '=stays:', f"cat >> '{log}'")       # a person's own logger
        self.wait_until(lambda: log.exists() and log.stat().st_size, 'the logger gets lines')
        self.assertIsNone(stays.poll())
        cases = [(signal.SIGHUP, os.killpg, 'yes'), (signal.SIGTERM, os.kill, 'yes'),       # the session is just made
                 (signal.SIGHUP, os.killpg, ''), (signal.SIGTERM, os.kill, ''), (signal.SIGINT, os.killpg, '')]
        with ThreadPoolExecutor() as pool:
            stuck = pool.map(self.end_a_start_with_a_stuck_answer, PROGRAMS)
            ends = list(pool.map(self.end_a_start, [f'ended-{number}' for number in range(len(cases))], cases))
        self.assertEqual(ends, [(('', ''), -sent) for sent, *_ in cases])
        self.assertEqual(list(stuck), [-signal.SIGTERM] * 2)
        self.assertEqual(self.sessions(), ['before', 'stays'])
        self.assertEqual((stays.communicate(timeout=20)[0].splitlines()[0], stays.returncode), ('STARTED stays', 0))
        lines = log.stat().st_size
        self.wait_until(lambda: log.stat().st_size > lines, 'the logger still gets lines')
        self.assertEqual(self.run_words(tmux, 'display-message', '-p', '-t', '=stays:', '#{pane_pipe}'), (0, '1\n'))
        second = self.start_sh('pr_watch', 'stays', FAILS='has-session')    # it looked before the session was there
        self.assertEqual((second.communicate(timeout=20)[0], second.returncode), ('', 1))
        self.assertEqual(self.sessions(), ['before', 'stays'])
        crash.touch()
        self.wait_until(lambda: self.sessions() == ['before'], 'the program has ended')

    def end_a_start(self, session, case):
        """What start.sh says and how it ends when it gets the signal before tmux has said that the session is made, or
        while it waits."""
        sent, send, late = case
        start = self.start_sh('pr_watch', session, SAYS_LATE=late)
        self.wait_until(lambda: session in self.sessions(), f'the session {session}')
        if not late:
            time.sleep(0.5)
        send(start.pid, sent)
        return start.communicate(timeout=20), start.returncode

    def end_a_start_with_a_stuck_answer(self, name):
        """How start.sh ends when it gets the signal while nobody takes its answer, as on a paused terminal."""
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        self.addCleanup(os.close, write)
        os.set_blocking(write, False)
        with suppress(BlockingIOError):
            while True:
                os.write(write, b'x' * 4096)
        os.set_blocking(write, True)
        start = self.start_sh(name, f'stuck-{name}', stdout=write)
        time.sleep(3)
        start.terminate()
        return start.wait(timeout=20)

    def split_each_new_session(self):
        """A person's own setting, by which the active pane is not the one of the program."""
        self.run_words(self.kit / 'own' / 'tmux', 'set-hook', '-g', 'session-created', "split-window 'sleep 60'")

    def replace_pr_watch(self, *lines):
        """These lines as the main() of pr_watch in the kit of this test."""
        (self.kit / 'services' / 'pr_watch' / 'watch.py').write_text('\n    '.join((
            'import os\nimport time\nfrom shared.why_program_ended import note_why_program_ended\n'
            '@note_why_program_ended\ndef main():', *lines)) + '\n')

    def start_sh(self, name, session, stdout=subprocess.PIPE, **env):
        """start.sh as it runs, in a process group of its own."""
        start = subprocess.Popen([self.kit / 'services' / name / 'start.sh'], cwd='/', start_new_session=True,
                                 env={**self.env, PROGRAMS[name][3]: session, **env}, text=True,
                                 stdout=stdout, stderr=subprocess.PIPE)
        self.addCleanup(start.communicate)
        self.addCleanup(start.kill)
        return start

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

    @unittest.skipUnless(shutil.which('tmux'), 'needs tmux')
    def test_start_sh_takes_the_name_that_follows_from_the_teams_name(self):
        self.own_tmux()
        self.run_words(self.kit / 'own' / 'tmux', 'new-session', '-d', '-s', 'before', '-c', self.kit, 'sleep 60')
        for program, setting in (('pr_watch', 'watch.name'), ('paca_receiver', 'paca_receiver.name')):
            start_sh = self.kit / 'services' / program / 'start.sh'
            (self.kit / 'workplace.local.toml').write_text('[team]\nname = "old"\n')
            code, out = self.run_words(start_sh, 'status')
            self.assertEqual((code, out.splitlines()[0]), (0, f"STOPPED old-{program.replace('_', '-')}"))
            (self.kit / 'workplace.local.toml').write_text('[team]\nname = "Old"\n')
            self.assertEqual(self.run_words(start_sh, 'status'), (1, f'NO_NAME {setting} follows from team.name, which '
                                                                     'is wrong: see bin/devloop workplace check\n'))

    def beside_another_kit(self, name):
        """The program of the first kit runs, a stand-in; the second kit has the same names, and then its own."""
        *_, variable, default = PROGRAMS[name]
        table = {'pr_watch': 'watch'}.get(name, name)
        tmux, second = self.kit / 'own' / 'tmux', Path(f'{self.kit}-#Sé-{name}')
        settings = tomllib.loads((second / 'workplace.local.toml').read_text())

        def start_sh(word, kit=second, **env):
            return self.run_words(kit / 'services' / name / 'start.sh', word, **env)
        self.run_words(tmux, 'new-session', '-d', '-s', default, '-c', self.kit, 'sleep 60')
        code, out = start_sh('status', self.kit / 'link')       # the stand-in holds no lock
        self.assertEqual((code, out.splitlines()[0]), (0, f'STOPPED {default}'))
        for word in ('start', 'status', 'stop'):
            code, out = start_sh(word)
            self.assertEqual((code, out.splitlines()[0]), (1, f'OTHER_KIT {default} runs from {self.kit}, which is not '
                                                              'this kit: nothing was started or stopped'))
            self.assertIn(f' {table}.name in workplace.local.toml. ', out)
            for fails in ('display-message', 'has-session'):
                self.assertEqual(start_sh(word, FAILS=fails)[0], 1)
        self.assertEqual(start_sh('stop', FAILS='display-message has-session'), (0, f'NOT_RUNNING {default}\n'))
        self.assertIn(default, self.sessions())
        settings.setdefault(table, {})['name'] = f'my-{name}'       # what the hint says
        (second / 'workplace.local.toml').write_text(toml_text(settings))
        code, out = start_sh('start')
        self.assertEqual((code, out.splitlines()[0]), (0, f'STARTED my-{name}'))
        self.assertLessEqual({default, f'my-{name}'}, set(self.sessions()))
        self.assertEqual(start_sh('status', **{variable: 'x'})[1].splitlines()[0], 'RUNNING x')    # by its lock
        self.assertEqual(start_sh('stop'), (0, f'STOPPED my-{name}\n'))
        self.assertIn(default, self.sessions())


if __name__ == '__main__':
    unittest.main()
