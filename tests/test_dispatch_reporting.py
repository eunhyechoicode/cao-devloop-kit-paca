"""After the merge: a person's last check, the Result Summary, and closing the Story only when the
result has really reached Jira."""
import os
import unittest

from test_jira_flow import S, JiraCase, sha

REPORT = '''# Build and test
| step | command | result |
|---|---|---|
| install | npm ci | ok |
| test | npm test | 42 passed |
'''


class ReportingTest(JiraCase):
    def merge(self, human=False):
        self.to_pull_request()
        if human:
            self.jira.add('APPAI-470', labels=['human', 'after-merge'])
            self.st('sync')
            self.st('docs', '--head', sha(20))
        self.st('verify', '--head', sha(20))
        report = os.path.join(self.tmp.name, 'verify.md')
        with open(report, 'w') as fh:
            fh.write(REPORT)
        self.result('verify', 'PASS', sha(20), report=report)
        self.result('final', 'PASS', sha(20))
        self.assertIn('NOT_MERGED', self.st('merged', code=1))
        self.merged = True
        return self.st('merged')

    def test_the_result_reaches_jira_before_the_story_is_done(self):
        self.merge()
        self.assertEqual(self.status(), 'Review')
        self.assertTrue(self.next().startswith('REPORT result'))
        self.assertIn('REPORT_PENDING', self.st('close', '--result', 'merged', code=9))
        path = self.st('result').split('RESULT ', 1)[1].split('\n')[0]
        with open(path) as fh:
            text = fh.read()
        for part in ('https://github.com/owner/repo/pull/7', sha(20), 'test: 42 passed', 'APPAI-457', 'Left to check: nothing'):
            self.assertIn(part, text)
        self.assertTrue(self.next().startswith('REPORT field'))
        self.assertIn('does not hold this result yet', self.st('reported', '--step', 'field', code=1))
        self.jira.fields['customfield_10004'] = text
        self.st('reported', '--step', 'field')
        self.assertTrue(self.next().startswith('REPORT comment'))
        self.assertEqual(self.status(), 'Review')
        self.assertIn(f'JIRA {S} -> Done', self.st('reported', '--step', 'comment'))
        self.st('close', '--result', 'merged')
        self.assertEqual(self.next(), 'CLOSED merged')

    def test_a_lost_report_is_sent_again_without_any_development(self):
        self.merge()
        self.st('result')
        before = self.record()['tasks']
        self.st('reported', '--step', 'field', code=1)
        self.assertTrue(self.next().startswith('REPORT field'))
        self.assertIn('RESULT', self.st('result'))
        self.assertEqual(self.record()['tasks'], before)

    def test_closing_needs_the_done_status_in_jira(self):
        self.merge()
        with open(self.st('result').split('RESULT ', 1)[1].split('\n')[0]) as fh:
            self.jira.fields['customfield_10004'] = fh.read()
        self.st('reported', '--step', 'field')
        self.st('reported', '--step', 'comment')
        self.jira.items[S]['status'] = 'Review'    # the transition did not go through
        self.assertIn('REPORT_PENDING', self.st('close', '--result', 'merged', code=9))

    def test_a_check_after_the_merge_keeps_the_story_blocked(self):
        out = self.merge(human=True)
        self.assertNotIn('JIRA', out)
        self.assertTrue(self.next().startswith('BLOCKED reason=AFTER_MERGE resume=done'))
        self.assertIn('HUMAN_OPEN APPAI-470', self.st('close', '--result', 'merged', code=5))
        self.assertIn('HUMAN_OPEN', self.st('resume', '--note', 'n', code=1))
        self.assertIn('HUMAN_OPEN', self.st('result', code=1))
        self.jira.items['APPAI-470']['status'] = 'Done'
        self.st('sync')
        self.st('resume', '--note', 'checked on a phone')
        self.assertEqual(self.status(), 'Review')   # until the result is saved: never back to In Progress
        self.assertTrue(self.next().startswith('REPORT result'))

    def test_another_stop_does_not_skip_the_check_after_the_merge(self):
        self.merge(human=True)
        self.st('block', '--reason', 'AGENT_FAILURE', '--note', 'the developer is gone')
        self.assertNotIn('JIRA', self.st('resume', '--note', 'it is back'))
        self.assertEqual(self.status(), 'Review')
        self.assertTrue(self.next().startswith('BLOCKED reason=AFTER_MERGE resume=done'))

    def test_a_stop_after_the_merge_never_leads_back_to_development(self):
        self.merge()
        self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'Jira rejects the field')
        self.assertIn('reason=INFRASTRUCTURE resume=done', self.next())
        self.st('resume', '--note', 'fixed')
        self.assertEqual(self.status(), 'Review')
        self.assertTrue(self.next().startswith('REPORT result'))
        self.assertIn('is merged', self.st('close', '--result', 'abandoned', code=1))

    def test_a_result_with_a_local_path_is_refused(self):
        self.merge()
        self.assertIn('leak_check', self.st('result', '--tests', 'log in /Users/' + 'someone/x.log', code=1))


if __name__ == '__main__':
    unittest.main()
