"""`devloop agentsview`: what it prints and its exit status, with a stand-in for AgentsView."""
import contextlib
import io
from unittest import mock

from commands.agentsview import main
from tests.helpers.agentsview import AgentsViewCase


class AgentsViewCommandTest(AgentsViewCase):
    def run_command(self, *args):
        """What it printed, and what it gave to sys.exit()."""
        out, ended_with = io.TextIOWrapper(io.BytesIO()), None
        with mock.patch('commands.agentsview.load', return_value=self.cfg), \
                mock.patch('commands.agentsview.board_on'), mock.patch('commands.agentsview.require_valid'), \
                mock.patch('sys.argv', ['devloop agentsview', *args]), contextlib.redirect_stdout(out):
            try:
                main()
            except SystemExit as exc:
                ended_with = exc.code
        return out.buffer.getvalue(), ended_with

    def test_the_answer_is_printed_unchanged(self):
        printed = '{"messages": [{"content": "\u00e4\\r\\n"}]}\r\n\n'
        self.other_agentsview(session_messages=(0, printed))
        self.assertEqual(self.run_command('session', 'messages', 's1', '--around', '4'), (printed.encode(), None))

    def test_without_an_answer_one_line_says_why(self):
        """sys.exit() prints a text on standard error and ends with status 1."""
        self.other_agentsview(source_sync=(1, 'words'))
        self.assertEqual(self.run_command('session', 'get', 's1'),
                         (b'', 'FAILED AgentsView could not read the sessions in'))
