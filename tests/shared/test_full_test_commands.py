"""Which texts of `full_test_commands` can match a command of a shell line."""
import unittest

from shared.full_test_commands import can_match_a_command


class CanMatchACommandTest(unittest.TestCase):
    def test_only_one_plain_command_without_a_pattern_can(self):
        for can_match, texts in (
                (True, ('npm test', './check.sh 2>&1', "pytest 'x/*'", 'make "check all";')),
                (False, ('cd app && npm test', 'npm test | tail -5', 'npm test $A', 'A=1 npm test', 'pytest x/*',
                         'npm ci\nnpm test', 'npm test > a', 'npm test &'))):
            for text in texts:
                with self.subTest(text):
                    self.assertIs(can_match_a_command(text), can_match)


if __name__ == '__main__':
    unittest.main()
