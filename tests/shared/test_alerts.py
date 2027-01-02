"""The command for alerts, watch.notify_command: a real shell with a short limit. And the webhook for alerts: a server
on this machine."""
import contextlib
import gc
import html
import io
import json
import os
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
import warnings
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from shared.alerts import notify_user
from shared.github.api import GitHubError
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.paca.links import task_link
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


class Webhook(BaseHTTPRequestHandler):
    def do_POST(self):
        text = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['text']
        self.server.got.append((self.path, text))
        self.send_response(self.server.status, self.server.reason)
        self.end_headers()

    def log_message(self, *args):
        pass


class AlertWebhookTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.server = HTTPServer(('127.0.0.1', 0), Webhook)
        self.server.got, self.server.status, self.server.reason = [], 200, None
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close()))
        self.address, self.file = f'http://127.0.0.1:{self.server.server_port}', self.dir / 'zq7-file'
        self.cfg = {'state_dir': str(self.dir), 'owner_login': 'owner',
                    'watch': {'notify_webhook_file': str(self.file), 'notify_webhook_env': 'HOOK',
                              'notify_command': f'cat >{shlex.quote(str(self.dir))}/alert'}}
        self.github = GitHub()

    def save(self, address, mode=0o600):
        self.file.write_text(address + '\n')
        self.file.chmod(mode)

    def notify(self, body='b', link=''):
        """The channels in the log."""
        store = Store(self.cfg, 'watch')
        with mock.patch('shared.alerts.GitHubApp', return_value=self.github), \
                mock.patch.dict('os.environ', HOOK=f'{self.address}/variable', no_proxy='127.0.0.1'):
            self.assertTrue(notify_user(self.cfg, store, 't', body, link=link))
        return Path(store.path('log.md')).read_text().splitlines()[-1].split(' USER_ALERT t -> ')[1]

    def test_the_address_is_read_from_the_file_for_each_alert_and_from_the_variable_while_no_file_is_set(self):
        for address in ('file', 'new'):
            self.save(f'{self.address}/{address}')
            self.assertEqual(self.notify(), 'github, webhook, command')
        self.cfg['watch']['notify_webhook_file'] = ''
        self.assertEqual(self.notify(), 'github, webhook, command')
        self.cfg['watch']['notify_webhook_env'] = ''
        self.assertEqual(self.notify(), 'github, command')
        self.assertEqual(self.server.got, [(f'/{path}', 't\n@owner b') for path in ('file', 'new', 'variable')])

    def test_a_file_of_no_use_is_a_failed_webhook_and_the_variable_does_not_replace_it(self):
        failed = 'github, webhook_failed:watch.notify_webhook_file: {}, command'
        self.assertEqual(self.notify(), failed.format('cannot read the file: No such file or directory'))
        self.save(f'{self.address}/file', 0o640)
        self.assertEqual(self.notify(), failed.format('the file is open to group or others; it needs mode 0600'))
        self.save('')
        self.assertEqual(self.notify(), failed.format('the file is empty'))
        self.assertEqual(self.server.got, [])

    def test_when_the_post_fails_the_address_is_nowhere(self):
        self.server.status, self.server.reason, printed = 500, f'bad {self.address}/zq7-key', io.StringIO()
        for address, error in ((f'{self.address}/zq7-key', 'HTTPError'), ('http://127.0.0.1:1/zq7-key', 'URLError'),
                               ('zq7-key', 'ValueError'), (f'{self.address}/zq7-key x', 'InvalidURL')):
            with self.subTest(error), contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed), \
                    warnings.catch_warnings():
                warnings.simplefilter('always')     # ResourceWarning too
                self.save(address)
                self.assertEqual(self.notify(), f'github, webhook_failed:{error}, command')
                gc.collect()
        self.assertEqual(printed.getvalue(), '')
        self.file.unlink()
        written = [path.read_text() for path in self.dir.rglob('*') if path.is_file()]
        self.assertEqual(len(written), 3)       # the log, the issue's text and what the command got
        self.assertNotIn('zq7', f'{written} {self.github.posted}')

    def test_only_the_webhook_gets_the_text_escaped_and_the_link_still_opens_the_story(self):
        self.save(self.address)
        body = 'a < b && c > d, <!channel> "x" &amp;'
        for web in ('https://board.example.org', 'https://board.example.org/a&b'):
            link = task_link({'paca': {'enabled': True, 'web_url': web}}, 'K-1')
            self.assertEqual(link, f'{web}/K-1')
            self.notify(body, link)
            _, text = self.server.got[-1]
            self.assertEqual(text, 't\n@owner a &lt; b &amp;&amp; c &gt; d, &lt;!channel&gt; "x" &amp;amp; '
                             + link.replace('&', '&amp;'))
            self.assertEqual(html.unescape(text.split()[-1]), link)     # as Slack reads it
            self.assertEqual((self.dir / 'alert').read_text(), f't\n@owner {body} {link}\n')
            self.assertEqual(self.github.posted[-1][1]['body'], f'@owner {body}\n')


if __name__ == '__main__':
    unittest.main()
