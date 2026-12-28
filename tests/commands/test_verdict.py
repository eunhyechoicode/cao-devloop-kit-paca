"""What `devloop verdict` answers to a mistyped argument, and how it reads what `devloop gh_app` prints."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from commands.verdict import main, pr_head
from shared.kit_folder import KIT_FOLDER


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


class GhAppTest(unittest.TestCase):
    def test_the_warning_about_a_newer_python_is_no_part_of_the_answer(self):
        kit = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (kit / 'bin').mkdir()
        shutil.copy(KIT_FOLDER / 'bin' / 'devloop', kit / 'bin')
        (kit / 'commands').mkdir()
        (kit / 'commands/gh_app.py').write_text('def main():\n    print(\'{"head": {"sha": "abc7"}}\')\n')
        with mock.patch('commands.verdict.KIT_FOLDER', str(kit)):
            self.assertEqual(pr_head(7), 'abc7')
            older = '1.2.3'     # than any that runs this
            (kit / '.tool-versions').write_text(f'python {older}\n')
            self.assertEqual(pr_head(7), 'abc7')


if __name__ == '__main__':
    unittest.main()
