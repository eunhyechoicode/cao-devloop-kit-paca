"""The command for alerts, watch.notify_command: a real shell with a short limit."""
import os
import select
import shutil
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shared.alerts import notify_user
from shared.github.api import GitHubError
from shared.store import Store
from tests.helpers.github import GitHub


class AlertCommandTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.github = GitHub()

    def notify(self, command, limit, webhook=None):
        """(what notify_user() answers, the channels in the log)"""
        cfg = {'state_dir': str(self.dir), 'owner_login': 'owner',
               'watch': {'notify_webhook_env': 'HOOK', 'notify_command': f'cd {self.dir}; {command}'}}
        store = Store(cfg, 'watch')
        with mock.patch('shared.alerts.ALERT_COMMAND_TIMEOUT_SECONDS', limit), \
                mock.patch('shared.alerts.GitHubApp', return_value=self.github), \
                mock.patch.dict('os.environ', HOOK='http://127.0.0.1:9/x'), \
                mock.patch('urllib.request.urlopen', side_effect=webhook):
            took = notify_user(cfg, store, 't', 'one\r\ntwo')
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

    def test_a_command_that_ends_in_time_gets_the_text_and_counts_by_its_exit_status(self):
        dropped = '[ /dev/stdout -ef /dev/null ] && [ /dev/stderr -ef /dev/null ]'
        self.assertEqual(self.notify(f'cat >alert; {dropped} && exit 3', 5),
                         (True, 'github, webhook, command_failed:3'))
        self.assertEqual((self.dir / 'alert').read_bytes(), b't\n@owner one\r\ntwo\n')


if __name__ == '__main__':
    unittest.main()
