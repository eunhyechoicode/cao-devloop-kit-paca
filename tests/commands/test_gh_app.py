"""How `devloop gh_app` refuses a text with a leak: with the name of its argument, or of the file it comes from."""
import tempfile
import unittest
from unittest import mock

from commands.gh_app import main
from tests.helpers.github import GitHub

LEAK = 'see /home/' + 'someone/notes'
SHA = 'a' * 40


class LeakTest(unittest.TestCase):
    def refusal(self, *arguments):
        """The words that the command ends with. Nothing was posted."""
        github = GitHub()
        with mock.patch('sys.argv', ['devloop gh_app', *arguments]), mock.patch('commands.gh_app.load'), \
                mock.patch('commands.gh_app.GitHubApp', return_value=github), self.assertRaises(SystemExit) as end:
            main()
        self.assertEqual(github.posted, [])
        return end.exception.code

    def test_a_leak_in_the_description_is_refused_with_the_name_of_the_argument(self):
        self.assertEqual(self.refusal('status', '--sha', SHA, '--context', 'review', '--state', 'success',
                                      '--description', LEAK), 'REFUSED leak_check in --description')

    def test_a_leak_in_a_text_from_a_file_is_refused_with_the_name_of_the_file(self):
        with tempfile.NamedTemporaryFile('w', encoding='utf-8') as file:
            file.write(LEAK)
            file.flush()
            for arguments in (('comment', '--pr', '7', '--body-file', file.name),
                              ('check', '--sha', SHA, '--name', 'build', '--title', 'PASS', '--conclusion', 'success',
                               '--summary-file', file.name)):
                with self.subTest(arguments[0]):
                    self.assertEqual(self.refusal(*arguments), (
                        f'REFUSED leak_check: home_path in {file.name}\nhint: remove local paths, addresses, tokens '
                        'and e-mail addresses, then run the same command again'))


if __name__ == '__main__':
    unittest.main()
