"""`devloop agentsview` in a process of its own: what it prints and its exit status, with a stand-in for AgentsView."""
import shutil
import subprocess
import sys

from shared.kit_folder import KIT_FOLDER as ROOT
from tests.helpers.agentsview import AgentsViewCase

# The command in another home folder than that of the account, where AgentsView's own settings may stand.
IN_ANOTHER_HOME = '''from types import SimpleNamespace
from unittest import mock
from commands.agentsview import main
with mock.patch('pwd.getpwuid', return_value=SimpleNamespace(pw_dir={!r})):
    main()
'''


class AgentsViewCommandTest(AgentsViewCase):
    def run_command(self, *args):
        """Its exit status, its output and its errors, with the settings that the kit is shipped with."""
        shutil.copy(ROOT / 'workplace.toml', self.home)
        done = subprocess.run([sys.executable, '-c', IN_ANOTHER_HOME.format(str(self.home)), *args], cwd=ROOT, env={
            'DEVLOOP_KIT': str(self.home), 'HOME': str(self.home), 'PATH': str(self.program.parent)},
            capture_output=True)
        return done.returncode, done.stdout, done.stderr

    def test_the_answer_is_printed_unchanged_and_nothing_else(self):
        printed = '{"messages": [{"content": "\u00e4\\r\\n"}]}\r\n\n'
        self.other_agentsview(session_messages=(0, printed))
        self.assertEqual(self.run_command('session', 'messages', 's1', '--around', '4'), (0, printed.encode(), b''))
        _, variables = self.given_to_agentsview()[1]
        self.assertEqual((variables['CLAUDE_PROJECTS_DIR'], variables['CODEX_SESSIONS_DIR']),
                         (f'{self.home}/.claude/projects', f'{self.home}/.codex/sessions'))

    def test_without_an_answer_one_line_says_why(self):
        self.other_agentsview(source_sync=(7, 'words'))
        self.assertEqual(self.run_command('session', 'get', 's1'),
                         (1, b'', b'FAILED AgentsView could not read the sessions in\n'))
