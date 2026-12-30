"""What `devloop verdict` answers to a mistyped argument, what it posts, and how it says that a post was refused."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from commands.verdict import main
from shared.github.api import GitHubError
from shared.team.roles import TeamRole
from tests.helpers.github import GitHub

HEAD = 'c' * 40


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


class PostTest(unittest.TestCase):
    """What the command posts and says, with a stand-in for GitHub."""
    CFG = {'repo': 'o/r', 'checks': {'task_review': 'review', 'codex': 'build', 'final': 'accepted'},
           'team': {TeamRole.REVIEWER: {'label': 'Reviewer'}, TeamRole.REVIEWER_HARD: {'label': 'Reviewer 2'},
                    TeamRole.CONDUCTOR: {'label': 'Conductor'}}}

    def setUp(self):
        self.github = GitHub()
        self.github.get = lambda path: {'pulls/7': {'head': {'sha': HEAD}}}[path]

    def verdict(self, command, word, report='Looks right.', **more):
        """(exit code or the words of the end, what was printed without the path of the report)."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / 'report.md').write_text(report)
        options = {'story': 'K-1', 'head': HEAD, 'report': folder / 'report.md', 'verdict': word, **more}
        arguments = [str(part) for name, value in options.items() for part in (f'--{name}', value)]
        with mock.patch('sys.argv', ['devloop verdict', command, *arguments]), \
                mock.patch('commands.verdict.load', return_value={**self.CFG, 'state_dir': str(folder)}), \
                mock.patch('commands.verdict.task_actor', return_value=TeamRole.REVIEWER), \
                mock.patch('commands.verdict.GitHubApp', return_value=self.github), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                end = main()
            except SystemExit as exc:
                end = exc.code
        said = [line.split(' report=')[0] for line in out.getvalue().split('\n') if line]
        return end, [line for line in said if not line.startswith('REPORT ')]

    def test_each_verdict_is_posted_and_the_line_of_each_post_is_printed(self):
        end, said = self.verdict('task', 'FAIL', stage='review', task='K-2')
        self.assertEqual((end, said), (None, [f'STATUS review=failure sha={HEAD[:12]}',
                                              f'REVIEW K-2 FAIL head={HEAD}']))
        end, said = self.verdict('pr', 'PASS', pr=7)
        self.assertEqual((end, said), (None, [f'CHECK build=success sha={HEAD[:12]} url=https://example.com/41',
                                              f'VERIFY pr=7 PASS head={HEAD}']))
        end, said = self.verdict('final', 'APPROVE', pr=7)
        self.assertEqual((end, [line.split()[0] for line in said]), (None, ['REVIEW', 'CHECK', 'FINAL']))
        self.assertEqual(self.github.posted, [
            (f'/statuses/{HEAD}', {'state': 'failure', 'context': 'review',
                                   'description': 'FAIL by Reviewer (K-2): Looks right.'}),
            ('/check-runs', {'name': 'build', 'head_sha': HEAD, 'status': 'completed', 'conclusion': 'success',
                             'output': {'title': 'PASS: build and tests by Reviewer 2', 'summary': 'Looks right.'}}),
            ('/pulls/7/reviews', {'commit_id': HEAD, 'event': 'APPROVE', 'body': 'Looks right.'}),
            ('/check-runs', {'name': 'accepted', 'head_sha': HEAD, 'status': 'completed', 'conclusion': 'success',
                             'output': {'title': 'APPROVE: acceptance review by Conductor',
                                        'summary': 'Looks right.'}})])

    def test_a_refusal_of_github_ends_it_with_the_words_of_gh_app(self):
        refuse = mock.Mock(side_effect=GitHubError(403, 'not accessible'))
        words = ('FAILED {}: github 403: not accessible\nhint: check the App permissions in docs/github-app.md and '
                 'that the App is installed on the repo')
        self.github.post = refuse
        self.assertEqual(self.verdict('task', 'PASS', stage='review', task='K-2'), (words.format('status'), []))
        self.assertEqual(self.verdict('pr', 'PASS', pr=7), (words.format('check'), []))
        self.assertEqual(self.verdict('final', 'APPROVE', pr=7), (words.format('review'), []))
        self.github.get = refuse
        self.assertEqual(self.verdict('final', 'APPROVE', pr=7), (words.format('get'), []))

    def test_the_words_of_a_refusal_have_lf_line_breaks(self):
        self.github.post = mock.Mock(side_effect=GitHubError(502, 'a\r\nb\rc\r\n'))
        self.assertEqual(self.verdict('task', 'PASS', stage='review', task='K-2'),
                         ('FAILED status: github 502: a\nb\nc', []))

    def test_the_line_of_a_post_has_lf_where_the_check_name_has_a_cr(self):
        names = {'task_review': 'a\rb', 'codex': 'c\r\nd', 'final': 'e\rf'}
        with mock.patch.dict(self.CFG, checks=names):
            said = [self.verdict('task', 'PASS', stage='review', task='K-2')[1], self.verdict('pr', 'PASS', pr=7)[1],
                    self.verdict('final', 'APPROVE', pr=7)[1][1:]]
        self.assertEqual([lines[:2] for lines in said], [
            ['STATUS a', f'b=success sha={HEAD[:12]}'],
            ['CHECK c', f'd=success sha={HEAD[:12]} url=https://example.com/41'],
            ['CHECK e', f'f=success sha={HEAD[:12]} url=https://example.com/41']])
        self.assertEqual([body.get('context') or body.get('name') for path, body in self.github.posted
                          if 'reviews' not in path], list(names.values()))

    def test_a_leak_that_only_the_shortened_line_of_the_report_has_is_refused(self):
        address = '10.' + '1.2.3'
        report = 'x' * (110 - len(address) - 1) + f' {address}456'       # an address once the line is cut
        self.assertEqual(self.verdict('task', 'PASS', report, stage='review', task='K-2'),
                         ('REFUSED leak_check in --description', []))
        self.assertEqual(self.github.posted, [])

    def test_a_leak_in_the_file_of_the_report_is_refused_before_anything_is_posted(self):
        report = 'Looks right.\nSee /home/' + 'someone/notes'       # the line that is posted has none
        end, _ = self.verdict('task', 'PASS', report, stage='review', task='K-2')
        self.assertEqual(self.github.posted, [])
        self.assertRegex(end, r'\AREFUSED leak_check: home_path in .*/report\.md\nhint: ')


if __name__ == '__main__':
    unittest.main()
