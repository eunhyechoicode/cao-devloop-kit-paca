"""The table of the commands of devloop story, and what runs a command."""
import unittest

from commands.story import COMMANDS, LEAVES_OUT, ONLY_LOOK, parser
from services.pr_watch.watch import last_action
from tests.helpers.story import StoryCase, sha


class CommandsTest(unittest.TestCase):
    def test_the_table_has_the_commands_of_the_arguments_in_their_order(self):
        self.assertIn('{' + ','.join(COMMANDS) + '}', parser().format_usage())
        self.assertLessEqual({*ONLY_LOOK, *LEAVES_OUT}, set(COMMANDS))


class RunCommandTest(StoryCase):
    def test_a_command_notes_the_conductors_last_action(self):
        self.assertIsNone(last_action(self.cfg))
        self.open()
        self.assertIsNotNone(last_action(self.cfg))

    def test_describe_replaces_the_reason_and_the_criteria(self):
        self.open()
        self.st('describe', '--why', 'old', '--criterion', 'old')
        self.assertEqual(self.st('describe', '--why', 'new', '--criterion', 'one'), 'DESCRIBED APPAI-456 criteria=1\n')
        self.assertEqual((self.record()['why'], self.record()['criteria']), ('new', ['one']))

    def test_what_needs_a_pull_request_is_refused_before_there_is_one(self):
        self.open()
        for command in (['docs', '--head', sha(1)], ['verify', '--head', sha(1)], ['merged'],
                        ['pr-result', '--stage', 'verify', '--verdict', 'PASS', '--head', sha(1), '--report', 'r']):
            with self.subTest(command[0]):
                self.assertIn('NO_PR APPAI-456', self.st(*command, code=1))


if __name__ == '__main__':
    unittest.main()
