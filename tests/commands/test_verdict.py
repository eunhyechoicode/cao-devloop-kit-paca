"""What `devloop verdict` answers to a mistyped argument."""
import contextlib
import io
import unittest
from unittest import mock

from commands.verdict import main


class ArgumentsTest(unittest.TestCase):
    def test_a_near_miss_of_a_stage_or_a_verdict_is_answered_with_the_plain_word(self):
        given = ('--story', 'K-1', '--head', 'a' * 40, '--report', 'r')
        task = ('task', '--task', 'K-2', *given)
        for arguments, says in (
                ((*task, '--verdict', 'PASS', '--stage', 'revew'),
                 "'revew', maybe you meant 'review'? (choose from 'review', 'filter')"),
                ((*task, '--stage', 'review', '--verdict', 'PAS'),
                 "'PAS', maybe you meant 'PASS'? (choose from 'PASS', 'FAIL')"),
                (('pr', '--pr', '7', *given, '--verdict', 'PAS'),
                 "'PAS', maybe you meant 'PASS'? (choose from 'PASS', 'FAIL', 'ENV_FAIL')")):
            with self.subTest(arguments[-2:]), mock.patch('sys.argv', ['devloop verdict', *arguments]), \
                    contextlib.redirect_stderr(io.StringIO()) as answer:
                with self.assertRaises(SystemExit):
                    main()
                self.assertIn(f'invalid choice: {says}\n', answer.getvalue())


if __name__ == '__main__':
    unittest.main()
