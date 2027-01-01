"""After the merge: a person's last check, the Result Summary, and closing the Story only when the
Story is Done on the board."""
import os
import unittest
from pathlib import Path
from unittest import mock

from commands.gate.decision import decide
from services.pr_watch.watch import armed_stories, watched_prs
from shared.paca.api import Paca, PacaError
from shared.story.records import open_stories
from tests.helpers.old_kit import WITH_DEVLOOP, WITH_UNDERSCORE, record_with_old_names
from tests.helpers.story import S, StoryCase, sha
from tests.helpers.paca import DANA, DEVELOPER, uid

REPORT = '''# Build and test
| step | command | result |
|---|---|---|
| install | npm ci | ok |
| test | npm test | 42 passed |
'''


class ReportingTest(StoryCase):
    def merge(self, human=False):
        self.to_pull_request()
        if human:
            self.add('APPAI-470', who=[DANA])
            self.st('add-task', '--task', 'APPAI-470', '--summary', 's', '--owner', 'human', '--after-merge')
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

    def test_the_result_is_reported_before_the_story_is_done(self):
        self.merge()
        self.assertEqual(self.status(), 'Review')
        self.assertTrue(self.next().startswith('REPORT result'))
        self.assertIn('REPORT_PENDING', self.st('close', '--result', 'merged', code=9))
        path = self.st('result').split('RESULT ', 1)[1].split('\n')[0]
        with open(path) as fh:
            text = fh.read()
        # Each line after the summary is an item of a list: in Markdown no two of them become one paragraph.
        self.assertEqual(text.splitlines(), [
            self.record()['summary'], '', '- Pull request: https://github.com/owner/repo/pull/7 (merged)',
            f'- Verified commit: {sha(20)}', '- Tests: install: ok; test: 42 passed',
            '- Work items: APPAI-457 Title 457', '- Left to check: nothing'])
        self.assertTrue(self.next().startswith('REPORT field'))
        self.st('reported', '--step', 'field')
        self.assertTrue(self.next().startswith('REPORT comment'))
        self.assertEqual(self.status(), 'Review')
        self.st('reported', '--step', 'comment')
        self.assertEqual(self.status(), 'Done')
        self.st('close', '--result', 'merged')
        self.assertEqual(self.next(), 'CLOSED merged')

    def test_the_size_of_the_merged_pull_request_is_recorded_once(self):
        self.merge()
        size = {'additions': 120, 'deletions': 45, 'changed_files': 6}
        self.assertEqual(self.record()['merged_size'], size)
        with mock.patch.object(self, 'pull', return_value={**self.pull(7), 'additions': 9}):
            self.st('merged')
        self.assertEqual(self.record()['merged_size'], size)

    def test_a_size_that_github_left_out_is_recorded_as_missing(self):
        self.to_pull_request()
        self.merged = True
        answer = {**self.pull(7), 'additions': 0}
        del answer['deletions']
        with mock.patch.object(self, 'pull', return_value=answer):
            self.st('merged')
        self.assertEqual(self.record()['merged_size'],
                         {'additions': 0, 'deletions': {'not_recorded': 'GitHub left it out'}, 'changed_files': 6})

    def test_a_story_that_an_older_kit_closed_reads_as_before(self):
        """Its record has the names that the agents had then."""
        self.merge()
        self.st('result')
        for step in ('field', 'comment'):
            self.st('reported', '--step', step)
        self.st('close', '--result', 'merged')
        path, github = Path(self.cfg['state_dir'], 'stories', f'{S}.json'), mock.Mock(**{'get.return_value': []})

        def looks():
            return (self.st('show'), self.st('stats'), self.run_cli('list'), open_stories(self.cfg),
                    decide(self.cfg, self.record(), self.pull(7), *[[]] * 4, {}, {}, {}, 'bot'),
                    armed_stories(self.cfg, None, {}, {}, 0, 60), watched_prs(self.cfg, github))
        record, now = path.read_text(), looks()
        for names, by in ((WITH_DEVLOOP, 'devloop-reviewer'), (WITH_UNDERSCORE, 'reviewer')):
            path.write_text(record_with_old_names(record, names))
            self.assertIn(f'"by": "{by}"', path.read_text())
            self.assertEqual(looks(), now)

    def test_the_result_has_no_address_of_the_board(self):
        self.cfg['paca']['web_url'] = 'https://board.example.org'
        self.add('APPAI-471', who=[DANA], status='Done')
        self.change('APPAI-471', title='Check https://board.example.org/APPAI-471')
        self.merge()
        with open(self.st('result').split('RESULT ', 1)[1].split('\n')[0]) as fh:
            self.assertIn('APPAI-471 Check (board)/APPAI-471 (by a person)', fh.read())

    def test_a_lost_report_is_sent_again_without_any_development(self):
        self.merge()
        self.st('result')
        before = self.record()['tasks']
        self.assertTrue(self.next().startswith('REPORT field'))
        self.assertIn('RESULT', self.st('result'))
        self.assertEqual(self.record()['tasks'], before)

    def test_closing_needs_the_done_status_on_the_board(self):
        self.merge()
        self.st('result')
        self.st('reported', '--step', 'field')
        self.st('reported', '--step', 'comment')
        self.move(S, 'Review')                    # a person moved it back
        self.assertIn('REPORT_PENDING', self.st('close', '--result', 'merged', code=9))
        self.server.lists['/task-statuses'].append({'id': uid(19), 'name': 'DONE'})
        self.item(S)['status_id'] = uid(19)       # another status than Done
        self.assertIn('REPORT_PENDING', self.st('close', '--result', 'merged', code=9))
        with mock.patch.object(Paca, 'task', side_effect=PacaError(503, 'down')):
            self.assertIn('PACA_UNREADABLE', self.st('close', '--result', 'merged', code=1))
        self.assertEqual(self.record()['state'], 'pr')

    def test_closing_writes_what_is_missing_first(self):
        self.merge()
        self.st('result')
        self.st('reported', '--step', 'field')
        self.server.instead = (503, b'down')
        self.assertIn('BOARD_BEHIND', self.st('reported', '--step', 'comment'))
        self.assertIn(f'REPORT_PENDING {S} not on the board yet', self.st('close', '--result', 'merged', code=9))
        self.server.instead = None
        self.move(S, 'Refinement')
        self.assertIn(f'BLOCKED {S} reason=REFINEMENT', self.st('close', '--result', 'merged', code=11))
        self.move(S, 'Review')
        self.st('sync')
        self.assertEqual(self.next(), 'REPORT done')
        self.st('close', '--result', 'merged')
        self.assertEqual((self.status(), self.next()), ('Done', 'CLOSED merged'))

    def test_a_check_after_the_merge_keeps_the_story_blocked(self):
        self.merge(human=True)
        self.assertTrue(self.next().startswith('BLOCKED reason=AFTER_MERGE resume=done'))
        self.assertIn('HUMAN_OPEN APPAI-470', self.st('close', '--result', 'merged', code=5))
        self.assertIn('HUMAN_OPEN', self.st('resume', '--note', 'n', code=1))
        self.assertIn('HUMAN_OPEN', self.st('result', code=1))
        self.move('APPAI-470', 'Done')
        self.assertIn(f'RESUMED {S} reason=AFTER_MERGE', self.st('sync'))
        self.assertEqual(self.status(), 'Review')   # until the result is saved: never back to In Progress
        self.assertTrue(self.next().startswith('REPORT result'))

    def test_a_question_after_the_merge_ends_with_its_answer(self):
        self.merge(human=True)
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which phone', '--ask', DANA)
        self.st('merged')                         # devloop-pr-watch told it late
        self.move('APPAI-470', 'Done')
        self.st('sync')
        self.assertIn('waits for an answer', self.st('resume', '--note', 'n', code=1))
        self.st('resume', '--note', 'n', '--answered-in-chat')
        self.assertTrue(self.next().startswith('REPORT result'))

    def test_a_late_merged_leaves_another_stop_as_it_is(self):
        for refinement in (False, True):
            with self.subTest(refinement=refinement):
                self.setUp()
                self.merge(human=True)
                self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'the disk is full')
                if refinement:
                    self.move(S, 'Refinement')
                    self.st('sync', code=11)
                self.assertIn('waiting_for=APPAI-470', self.st('merged'))
                self.move('APPAI-470', 'Done')
                if refinement:
                    self.move(S, 'Review')
                self.st('sync')
                self.assertIn('BLOCKED reason=INFRASTRUCTURE', self.next())
                self.st('resume', '--note', 'there is room again')
                self.assertTrue(self.next().startswith('REPORT result'))

    def test_a_check_after_the_merge_is_not_lost_when_it_changes_hands(self):
        self.merge(human=True)
        for who in ([], [DEVELOPER]):
            self.give('APPAI-470', *who)
            self.assertIn('OWNER_CHANGED APPAI-470', self.st('sync', code=10))
            self.assertIn('HUMAN_OPEN APPAI-470', self.st('resume', '--note', 'n', code=1))
        self.give('APPAI-470', DANA)
        self.move('APPAI-470', 'Done')
        self.st('sync')
        self.assertTrue(self.next().startswith('REPORT result'))

    def test_the_report_waits_for_a_clean_sync(self):
        self.merge(human=True)
        self.move('APPAI-470', 'Done')
        self.take_out('APPAI-457')
        self.assertIn('NOT_A_SUBTASK APPAI-457', self.st('sync', code=10))
        self.assertTrue(self.next().startswith('SYNC_FIRST'))
        self.move('APPAI-470', 'Todo')            # reopened: first what is wrong, then the wait for the person
        self.st('sync', code=10)
        self.assertTrue(self.next().startswith('SYNC_FIRST'))
        self.item('APPAI-457')['parent_task_id'] = uid(556)
        self.st('sync')
        self.assertEqual(self.next(), 'AFTER_MERGE APPAI-470')
        self.move('APPAI-470', 'Done')
        self.st('sync')
        self.assertTrue(self.next().startswith('REPORT result'))

    def test_a_sync_that_is_only_due_does_not_hold_the_report(self):
        self.to_pull_request()
        self.to_gate()
        self.st('block', '--reason', 'DEPENDENCY', '--note', 'n')
        self.st('resume', '--note', 'n')          # asks for a sync; the person merges before it
        self.merged = True
        self.st('merged')
        self.assertTrue(self.next().startswith('REPORT result'))

    def test_another_stop_does_not_skip_the_check_after_the_merge(self):
        self.merge(human=True)
        self.st('block', '--reason', 'AGENT_FAILURE', '--note', 'the developer is gone')
        self.st('resume', '--note', 'it is back')
        self.assertEqual(self.status(), 'Review')
        self.assertTrue(self.next().startswith('BLOCKED reason=AFTER_MERGE resume=done'))

    def test_a_stop_after_the_merge_never_leads_back_to_development(self):
        self.merge()
        self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'Paca rejects the field')
        self.st('sync')                           # it ends only the wait for a person's task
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
