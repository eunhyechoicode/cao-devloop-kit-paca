"""The command for alerts, watch.notify_command: a real shell with a short limit."""
import os
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shared.alerts import notify_user
from shared.github.api import GitHubError
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.store import Store
from tests.helpers.github import GitHub

# A program of its own that sends an alert, in its main thread or in another one as the board reader does.
SENDS_AN_ALERT = """
import sys, threading
from shared.alerts import notify_user
from shared.store import Store
command, in_a_thread = sys.argv[1:]
cfg = {'state_dir': '.', 'owner_login': 'owner', 'watch': {'notify_command': command}}
alert = threading.Thread(target=notify_user, args=(cfg, Store(cfg, 'watch'), 't', 'b'), daemon=True)
alert.start() if in_a_thread == 'True' else alert.run()
threading.Event().wait()
"""


class AlertCommandTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.github = GitHub()

    def notify(self, command, limit, webhook=None, body='one\r\ntwo'):
        """(what notify_user() answers, the channels in the log)"""
        command = f'cd {shlex.quote(str(self.dir))} || exit; {command}'
        cfg = {'state_dir': str(self.dir), 'owner_login': 'owner',
               'watch': {'notify_webhook_env': 'HOOK', 'notify_command': command}}
        store = Store(cfg, 'watch')
        with mock.patch('shared.alerts.ALERT_COMMAND_TIMEOUT_SECONDS', limit), \
                mock.patch('shared.alerts.GitHubApp', return_value=self.github), \
                mock.patch.dict('os.environ', HOOK='http://127.0.0.1:9/x'), \
                mock.patch('urllib.request.urlopen', side_effect=webhook):
            took = notify_user(cfg, store, 't', body)
        return took, Path(store.path('log.md')).read_text().splitlines()[-1].split(' USER_ALERT t -> ')[1]

    def open_pipe(self):
        """The reading end of the pipe `held`. It comes to its end when no program has the pipe open any more."""
        os.mkfifo(self.dir / 'held')
        reading_end = os.open(self.dir / 'held', os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, reading_end)
        return reading_end

    def test_a_command_that_does_not_end_is_ended_with_its_process_group_and_counts_as_failed(self):
        held = self.open_pipe()
        self.github.down = GitHubError(0, 'no route')
        self.assertEqual(self.notify('exec 3>held; echo $$ >shell; sleep 60 & sleep 60', 1, OSError('refused')),
                         (False, 'github_failed:FAILED issue: github 0: no route, webhook_failed:OSError, '
                                 'command_timed_out'))
        self.assertTrue(select.select([held], [], [], 5)[0], 'a program of the command still runs')
        with self.assertRaises(ChildProcessError):      # its exit status was asked for already
            os.waitpid(int((self.dir / 'shell').read_text()), os.WNOHANG)

    def test_the_issue_and_the_webhook_are_sent_also_when_the_command_is_cut_off(self):
        self.assertEqual(self.notify('sleep 60', 0.1), (True, 'github, webhook, command_timed_out'))
        self.assertEqual(self.github.posted, [('/issues', {'title': 't', 'body': '@owner one\ntwo\n'})])

    def test_a_program_that_the_command_left_behind_is_not_waited_for_and_runs_on(self):
        held = self.open_pipe()
        self.assertEqual(self.notify('exec 3>held; cat >/dev/null; sleep 60 & echo $! >left_behind', 5),
                         (True, 'github, webhook, command'))
        self.addCleanup(os.kill, int((self.dir / 'left_behind').read_text()), signal.SIGKILL)
        self.assertFalse(select.select([held], [], [], 0.2)[0], 'it was ended')

    def test_a_program_that_is_left_behind_can_read_a_long_text_later(self):
        held, long = self.open_pipe(), 'x' * 200_000        # more than a pipe holds
        os.mkfifo(self.dir / 'go')
        go = os.open(self.dir / 'go', os.O_RDWR)            # for both, so that no side waits for the other to open it
        self.addCleanup(os.close, go)
        self.assertEqual(self.notify('exec 3>held 4<&0; (read go <go; cat >alert) <&4 &', 5, body=long),
                         (True, 'github, webhook, command'))
        os.write(go, b'now\n')
        self.assertTrue(select.select([held], [], [], 5)[0], 'it still reads')
        self.assertEqual((self.dir / 'alert').read_text(), f't\n@owner {long}\n')

    def assert_ended_with_its_program(self, ended_by, in_a_thread, ignores_sigterm=False):
        held = self.open_pipe()
        command = 'exec 3>held; echo $$ >&3; sleep 60 & sleep 60'
        if ignores_sigterm:
            command = f"trap '' TERM; {command}"
        program = subprocess.Popen([sys.executable, '-c', SENDS_AN_ALERT, command, str(in_a_thread)],
                                   cwd=self.dir, env=dict(os.environ, PYTHONPATH=str(ROOT)))
        self.addCleanup(program.kill)
        self.assertTrue(select.select([held], [], [], 10)[0], 'the command did not start')
        shell = int(os.read(held, 100))
        if ignores_sigterm:
            os.killpg(os.getpgid(shell), signal.SIGTERM)    # first: when the program has ended, the group may be gone
        program.send_signal(ended_by)
        self.assertEqual(program.wait(10), -ended_by)
        self.assertTrue(select.select([held], [], [], 5)[0], 'a program of the command still runs')

    def test_a_command_ends_with_the_program_that_sends_the_alert(self):
        self.assert_ended_with_its_program(signal.SIGHUP, in_a_thread=False)

    def test_a_command_ends_with_its_program_also_when_a_thread_sends_the_alert(self):
        self.assert_ended_with_its_program(signal.SIGTERM, in_a_thread=True)

    def test_a_command_that_ignores_sigterm_ends_with_its_program_also_when_the_whole_group_gets_one(self):
        self.assert_ended_with_its_program(signal.SIGTERM, in_a_thread=False, ignores_sigterm=True)

    def test_a_command_that_ends_in_time_gets_the_text_and_counts_by_its_exit_status(self):
        dropped = '[ /dev/stdout -ef /dev/null ] && [ /dev/stderr -ef /dev/null ]'
        self.assertEqual(self.notify(f'cat >alert; {dropped} && exit 3', 5),
                         (True, 'github, webhook, command_failed:3'))
        self.assertEqual((self.dir / 'alert').read_bytes(), b't\n@owner one\r\ntwo\n')


if __name__ == '__main__':
    unittest.main()
