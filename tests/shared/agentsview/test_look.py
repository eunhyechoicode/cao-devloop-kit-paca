"""One look into AgentsView, with a stand-in for the program and, for its server, a process that the test starts."""
import fcntl
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from shared.agentsview.look import LookFailed, look_into_agentsview
from shared.connections import AGENTSVIEW_SERVER_IDLE_SECONDS
from tests.helpers.agentsview import A_SERVER, NO_SERVER, AgentsViewCase

STATUS, SYNC = ['daemon', 'status'], ['source', 'sync', '--rescan']
PROBE = ['session', 'list', '--local', '--json', '--limit', '1']
GET = ['session', 'get', '--local', '--json', 's1']
LONG = 60       # seconds that a slow AgentsView takes: no test may last so long


class LookTest(AgentsViewCase):
    def look(self, *arguments):
        return look_into_agentsview(self.cfg, list(arguments))

    def commands(self):
        return [arguments for arguments, _ in self.given_to_agentsview()]

    def assert_fails(self, sentence, *arguments):
        with self.assertRaisesRegex(LookFailed, sentence) as failed:
            self.look(*(arguments or ('session', 'get', 's1')))
        self.assertNotRegex(str(failed.exception), rf'\n|\. |{self.ERRORS}')     # so it is one sentence of the kit

    def start_server(self):
        server = subprocess.Popen([sys.executable, '-I', '-c', 'import sys; sys.stdin.read()'], stdin=subprocess.PIPE)
        self.addCleanup(server.communicate)     # the end of its input ends it
        return server, f'{A_SERVER}  pid:     {server.pid}\n'

    def test_the_sessions_are_read_in_and_the_answer_is_passed_on_unchanged(self):
        printed = ' {"matches": [{"snippet": "\u00e4\\u00e4"}],\n"next_cursor": 7}\n\n'
        self.other_agentsview(session_search=(0, printed))
        self.assertEqual(self.look('session', 'search', 'TASK K-1', '--since', '14d', '--limit=5'), printed.encode())
        given = self.given_to_agentsview()
        self.assertEqual([arguments for arguments, _ in given], [STATUS, SYNC, STATUS, [
            'session', 'search', '--local', '--json', 'TASK K-1', '--since', '14d', '--limit=5']])
        # Only the sync may start a server.
        for (_, variables), no_daemon in zip(given, ('1', None, '1', '1'), strict=True):
            self.assertEqual(variables, dict.fromkeys(self.LEADS_ELSEWHERE) | {
                'HOME': str(self.home), 'CLAUDE_PROJECTS_DIR': '/its/claude', 'CODEX_SESSIONS_DIR': '/its/codex',
                'AGENTSVIEW_DAEMON_IDLE_TIMEOUT': f'{AGENTSVIEW_SERVER_IDLE_SECONDS}s',
                'AGENTSVIEW_DISABLE_UPDATE_CHECK': '1', 'AGENTSVIEW_TELEMETRY_ENABLED': '0',
                'AGENTSVIEW_NO_DAEMON': no_daemon})

    def test_a_server_that_runs_is_used_and_stays(self):
        server, status = self.start_server()
        self.other_agentsview(daemon_status=(0, status))
        self.assertEqual(self.look('session', 'get', 's1'), b'{"id": "s1"}\n')
        given = self.given_to_agentsview()
        self.assertEqual([arguments for arguments, _ in given], [STATUS, PROBE, SYNC, GET])
        self.assertEqual({variables['AGENTSVIEW_NO_DAEMON'] for _, variables in given}, {'1'})
        self.assertIsNone(server.poll())

    def test_a_server_of_another_version_stays_and_the_look_is_refused(self):
        server, status = self.start_server()
        for first_line in ('', 'agentsview found an incompatible running writable daemon.\n'):
            with self.subTest(first_line):
                self.other_agentsview(daemon_status=(0, first_line + status), session_list=(69, ''))
                self.assert_fails('of another version than the program')
                self.assertEqual(self.commands(), [STATUS, PROBE])
                self.assertIsNone(server.poll())

    def test_a_read_only_server_does_not_answer_for_the_archive_of_this_machine(self):
        self.other_agentsview(status_after_sync=(0, NO_SERVER))
        self.assert_fails('a read-only one would answer from elsewhere')
        self.assertEqual(self.commands(), [STATUS, SYNC, STATUS])

    def test_a_look_that_is_not_permitted_starts_nothing(self):
        self.assert_fails('not permitted, only these are: session search PATTERN with ', 'session', 'delete', 's1')
        self.assertEqual(self.commands(), [])

    def test_settings_that_lead_elsewhere_start_nothing(self):
        file = self.home / '.agentsview' / 'config.toml'
        file.parent.mkdir()
        for settings, sentence in (
                ('host = "0.0.0.0"\n', 'other machines can reach'),
                # AgentsView takes each of these names in any spelling.
                ('[[REMOTE_HOSTS]]\nhost = "other"\n', 'name remote hosts'),
                ('Host = "0.0.0.0"\nrequire_auth = true\n', 'other machines can reach'),
                ('[Proxy]\nbind_host = "0.0.0.0"\n', 'other machines can reach'),
                ('[proxy]\nBind_Host = "0.0.0.0"\n', 'other machines can reach')):
            with self.subTest(settings):
                file.write_text(settings)
                self.assert_fails(sentence)
                self.assertEqual((self.commands(), file.read_text()), ([], settings))

    def test_a_step_that_fails_ends_the_look(self):
        for step, sentence, commands in (
                ('daemon_status', 'did not say whether its server runs', [STATUS]),
                ('source_sync', 'could not read the sessions in', [STATUS, SYNC]),
                ('status_after_sync', 'did not say whether its server runs', [STATUS, SYNC, STATUS]),
                ('session_get', 'refused the look', [STATUS, SYNC, STATUS, GET])):
            with self.subTest(step):
                self.other_agentsview(**{step: (1, '{"id": "s1"}')})
                self.assert_fails(sentence)
                self.assertEqual(self.commands(), commands)

    def test_an_answer_of_another_form_is_none(self):
        self.other_agentsview(session_get=(0, 'Session s1\n'))
        self.assert_fails('is not the JSON form of session get')

    def test_an_agentsview_that_is_missing_is_named(self):
        self.program.unlink()
        self.assert_fails('could not be started on this machine')

    def test_a_program_that_does_not_end_is_ended_in_time(self):
        for slow in ('source sync', 'session get'):
            with self.subTest(slow), open(self.home / 'runs', 'w') as runs:
                self.other_agentsview(f"""if command == {slow!r}:
    runs = open({runs.name!r})
    fcntl.flock(runs, fcntl.LOCK_EX)
    time.sleep({LONG})""")
                began = time.monotonic()
                with mock.patch('shared.agentsview.look.AGENTSVIEW_LOOK_TIMEOUT_SECONDS', 1):
                    self.assert_fails('not ready after 1 s')
                fcntl.flock(runs, fcntl.LOCK_EX | fcntl.LOCK_NB)        # an error while the program still runs
                self.assertLess(time.monotonic() - began, LONG / 2)     # so it did not end by itself
                self.assertEqual(self.commands()[-1][:2], slow.split())

    def test_the_sync_and_the_read_have_one_time_limit_together(self):
        self.other_agentsview("if command in ('source sync', 'session get'): time.sleep(1.2)")
        with mock.patch('shared.agentsview.look.AGENTSVIEW_LOOK_TIMEOUT_SECONDS', 2):
            self.assert_fails('not ready after 2 s')
        self.assertEqual(self.commands(), [STATUS, SYNC, STATUS, GET])

    def test_two_looks_at_once_both_get_their_answer(self):
        """Each sync ends only when the other one has begun too."""
        self.other_agentsview(f"""if command == 'source sync':
    open(os.path.join({str(self.home)!r}, f'sync-{{os.getpid()}}'), 'w').close()
    while sum(name.startswith('sync-') for name in os.listdir({str(self.home)!r})) < 2: time.sleep(0.01)
if command == 'session get':
    print(json.dumps({{'id': sys.argv[-1]}}))
    sys.exit()""")
        with mock.patch('shared.agentsview.look.AGENTSVIEW_LOOK_TIMEOUT_SECONDS', LONG / 2), \
                ThreadPoolExecutor() as pool:
            answers = list(pool.map(lambda session: self.look('session', 'get', session), ('s1', 's2')))
        self.assertEqual(answers, [b'{"id": "s1"}\n', b'{"id": "s2"}\n'])
