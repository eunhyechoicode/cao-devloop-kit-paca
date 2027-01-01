"""The sums of a role over its sessions. The counts of the sessions are given."""
import unittest
from unittest import mock

from commands.story_commands.tool_calls import add_up_calls
from commands.story_commands.tool_calls_by_role import tool_calls_by_role
from shared.story.records import not_recorded


class ToolCallsByRoleTest(unittest.TestCase):
    def add_up(self, *counts):
        """`counts` are (role, what the count of one of its sessions gives or raises)."""
        with mock.patch('commands.story_commands.tool_calls_by_role.count_tool_calls',
                        side_effect=[count for _, count in counts]):
            return tool_calls_by_role({}, {'sessions': [{'role': role, 'session_id': 's'} for role, _ in counts]})

    def test_the_sessions_of_a_role_are_added_up(self):
        no_mark = not_recorded('no mark')
        found = self.add_up(('x', {'calls': 10, 'failed_calls': 3}), ('y', {'calls': 7, 'failed_calls': no_mark}),
                            ('x', {'calls': 200, 'failed_calls': 40}), ('y', {'calls': 5, 'failed_calls': no_mark}))
        self.assertEqual(found, {'x': {'calls': 210, 'failed_calls': 43}, 'y': {'calls': 12, 'failed_calls': no_mark}})

    def test_a_role_is_not_measured_when_one_of_its_sessions_is_not(self):
        measured, not_found = {'calls': 1}, not_recorded('no conversation file fits')
        found = self.add_up(('x', measured), ('x', not_found), ('y', OSError('/a/path')), ('y', measured),
                            ('z', measured))
        self.assertEqual(found, {
            'x': not_found, 'y': not_recorded('a conversation file could not be read: OSError'), 'z': measured})

    def test_a_session_in_which_the_role_used_nothing_counts_as_0(self):
        cfg = {'full_test_commands': []}
        measured = {**add_up_calls(cfg), 'calls': 3, 'failed_calls': not_recorded('no mark')}
        sessions = [{'role': role, 'session_id': session_id}
                    for role, session_id in (('x', 'unused'), ('x', 's1'), ('y', 'unused'))]
        with mock.patch('commands.story_commands.tool_calls_by_role.count_tool_calls', return_value=measured), \
                mock.patch('commands.story_commands.tool_calls_by_role.used_nothing',
                           lambda cfg, data, session: session['session_id'] == 'unused'):
            self.assertEqual(tool_calls_by_role(cfg, {'sessions': sessions}), {'x': measured, 'y': add_up_calls(cfg)})


if __name__ == '__main__':
    unittest.main()
