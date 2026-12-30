"""The status of the Story on the board while its tasks and its pull request take their steps."""
import itertools
import unittest

from shared.story.records import write_auto_merge
from tests.helpers.paca import DANA
from tests.helpers.story import S, StoryCase, sha


class StatusTest(StoryCase):
    def test_the_story_stays_in_progress_while_tasks_are_reviewed(self):
        self.open()
        self.add('APPAI-457')
        self.st('sync')
        self.st('task', '--task', 'APPAI-457', '--status', 'implementing', '--lane', 'hard')
        self.assertEqual((self.status(), self.status('APPAI-457')), ('In Progress', 'In Progress'))
        self.st('task', '--task', 'APPAI-457', '--status', 'review', '--head', sha(10), code=1)     # the base is missing
        self.st('task', '--task', 'APPAI-457', '--status', 'review', '--base', sha(9), '--head', sha(10))
        self.assertEqual((self.status(), self.status('APPAI-457')), ('In Progress', 'Review'))
        self.st('review', '--task', 'APPAI-457', '--stage', 'review', '--verdict', 'FAIL', '--head', sha(10), '--report', 'r')
        self.st('task', '--task', 'APPAI-457', '--status', 'filter')
        self.assertEqual((self.status(), self.status('APPAI-457')), ('In Progress', 'Review'))
        self.st('review', '--task', 'APPAI-457', '--stage', 'filter', '--verdict', 'FAIL', '--head', sha(10), '--report', 'r')
        self.st('task', '--task', 'APPAI-457', '--status', 'fixing')
        self.assertEqual((self.status(), self.status('APPAI-457')), ('In Progress', 'In Progress'))

    def test_review_from_the_verify_on_then_the_gate(self):
        self.to_pull_request()
        self.assertTrue(self.next().startswith('VERIFY pr=7'))
        self.assertEqual(self.status(), 'In Progress')
        self.st('verify', '--head', sha(20))
        self.assertEqual(self.status(), 'Review')
        self.assertTrue(self.next().startswith('VERIFY_SENT'))
        self.result('verify', 'PASS', sha(20))
        self.assertEqual(self.status(), 'Review')
        self.assertTrue(self.next().startswith('FINAL_REVIEW'))
        self.result('final', 'PASS', sha(20))
        self.assertTrue(self.next().startswith('GATE'))
        write_auto_merge(self.cfg, S, sha(20))
        self.assertTrue(self.next().startswith('ARMED'))

    def test_a_defect_in_the_pull_request_becomes_a_bug_with_both_reviews(self):
        for stage in ('verify', 'final'):
            with self.subTest(stage):
                self.setUp()
                self.to_pull_request()
                self.st('verify', '--head', sha(20))
                if stage == 'final':
                    self.result('verify', 'PASS', sha(20))
                self.result(stage, 'FAIL', sha(20))
                self.assertEqual(self.status(), 'In Progress')
                self.assertTrue(self.next().startswith(f'FIX_NEEDED from={stage}'))
                self.st('add-task', '--task', 'APPAI-460', '--type', 'Bug', '--summary', 'fix it')
                self.add('APPAI-460', 'Bug')
                self.st('sync')
                self.assertTrue(self.next().startswith('NEXT APPAI-460'))
                self.st('verify', '--head', sha(30), code=1)
                self.do_task('APPAI-460', 30)
                self.st('sync')
                self.assertTrue(self.next().startswith('REFRESH_DOCS'))
                self.st('verify', '--head', sha(30), code=1)     # the records are older than the Bug
                self.st('docs', '--head', sha(31))
                self.assertIn(sha(31), self.next())
                self.assertTrue(self.next().startswith('VERIFY pr=7'))
                self.to_gate(31)
                self.assertTrue(self.next().startswith('GATE'))

    def test_without_task_records_a_fix_still_leads_to_a_new_verify(self):
        self.cfg['doc_tasks']['enabled'] = False
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.result('verify', 'FAIL', sha(20))
        self.add('APPAI-460', 'Bug')
        self.st('sync')
        self.do_task('APPAI-460', 30)
        self.st('sync')
        self.assertEqual(self.next(), f'VERIFY pr=7 head={sha(30)}')

    def test_work_a_person_adds_while_the_pull_request_is_open_joins_the_story(self):
        stop = lambda: self.st('block', '--reason', 'DEPENDENCY', '--note', 'n')
        go_on = lambda: self.st('resume', '--note', 'n')
        start = lambda: self.st('task', '--task', 'APPAI-461', '--status', 'implementing', '--lane', 'normal')

        def with_a_bug(stage='verify'):
            self.setUp()
            self.to_pull_request()
            self.st('verify', '--head', sha(20))
            if stage == 'final':
                self.result('verify', 'PASS', sha(20))
            self.add('APPAI-461', 'Bug')
            self.assertIn('NEW APPAI-461', self.st('sync'))
            self.assertTrue(self.next().startswith('NEXT APPAI-461'))

        def drop():
            self.take_out('APPAI-461')
            self.assertIn('NOT_A_SUBTASK APPAI-461', self.st('sync', code=10))
            self.st('drop-task', '--task', 'APPAI-461', '--note', 'not wanted')

        for stage, started, stopped in itertools.product(('verify', 'final'), (False, True), (False, True)):
            with self.subTest(stage=stage, started_before_the_result=started, stopped=stopped):
                with_a_bug(stage)
                if started:
                    start()
                if stopped:
                    stop()
                self.result(stage, 'PASS', sha(20))
                if stopped:
                    go_on()
                if not started:
                    self.assertEqual(self.status(), 'Review')
                    start()
                self.assertEqual(self.status(), 'In Progress')
                self.st('sync')
                self.assertTrue(self.next().startswith('NEXT APPAI-461 status=implementing'))
                if stopped:
                    stop()
                drop()
                if stopped:
                    go_on()
                self.st('sync')
                self.assertTrue(self.next().startswith('FINAL_REVIEW' if stage == 'verify' else 'GATE'))
                self.assertEqual(self.status(), 'Review')
        steps = {'start': start, 'stop': stop, 'go_on': go_on, 'drop': drop}
        for order, status in (('start ENV_FAIL drop', 'Review'), ('ENV_FAIL start drop', 'Review'),
                              ('stop go_on start drop', 'Review'), ('FAIL start drop', 'In Progress')):
            with self.subTest(order):
                with_a_bug()
                for step in order.split():
                    steps[step]() if step in steps else self.result('verify', step, sha(20))
                self.assertEqual(self.status(), status)

    def test_only_new_code_takes_a_checked_story_out_of_review(self):
        self.to_pull_request()
        self.to_gate()
        self.add('APPAI-470', who=[DANA])
        self.add('APPAI-471', 'Bug')
        self.st('sync')
        self.move('APPAI-470', 'Done')                                      # a person's: it brings no commit
        self.st('sync')
        self.assertEqual(self.status(), 'Review')
        self.cfg['paca']['enabled'] = False                                 # without the board the command says it
        self.st('task', '--task', 'APPAI-470', '--status', 'done')
        self.assertEqual(self.record()['board_status'], 'review')
        self.cfg['paca']['enabled'] = True
        self.do_task('APPAI-471', 30)
        self.assertEqual(self.status(), 'In Progress')                      # until its own verify

    def test_work_added_after_arming_is_for_a_follow_up_story(self):
        self.to_pull_request()
        self.to_gate()
        write_auto_merge(self.cfg, S, sha(20))
        self.add('APPAI-461', 'Bug')
        self.assertIn('LATE APPAI-461', self.st('sync'))
        self.assertEqual(len(self.record()['tasks']), 1)
        self.st('add-task', '--task', 'APPAI-462', '--summary', 'x', code=1)

    def test_a_result_for_an_older_head_is_refused(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.assertIn('STALE', self.result('verify', 'PASS', sha(19), code=1))

    def test_a_near_miss_of_an_argument_is_answered_with_the_plain_word(self):
        for command, says in (
                (('task', '--task', 'APPAI-457', '--status', 'doing'),
                 "'doing', maybe you meant 'done'? (choose from 'todo', 'implementing', 'review', 'filter', 'fixing', "
                 "'done')"),
                (('block', '--note', 'wait', '--reason', 'HUMAN_DECISIO'),
                 "'HUMAN_DECISIO', maybe you meant 'HUMAN_DECISION'? (choose from 'HUMAN_DECISION', 'HUMAN_APPROVAL', "
                 "'DEPENDENCY', 'INFRASTRUCTURE', 'AGENT_FAILURE', 'RETRY_LIMIT')"),
                (('add-task', '--task', 'APPAI-457', '--summary', 's', '--lane', 'hrd'),
                 "'hrd', maybe you meant 'hard'? (choose from 'normal', 'hard')"),
                (('close', '--result', 'merge'),
                 "'merge', maybe you meant 'merged'? (choose from 'merged', 'abandoned')")):
            with self.subTest(command[0]):
                self.assertIn(f'invalid choice: {says}\n', self.st(*command, code=2))

    def test_a_near_miss_of_an_owner_a_source_a_stage_or_a_verdict_is_too(self):
        add, report = ('add-task', '--task', 'APPAI-457', '--summary', 's'), ('--head', sha(1), '--report', 'r')
        review = ('review', '--task', 'APPAI-457', *report)
        for command, says in (
                ((*add, '--owner', 'humn'), "'humn', maybe you meant 'human'? (choose from 'ai', 'human')"),
                ((*add, '--source', 'manul'), "'manul', maybe you meant 'manual'? (choose from 'agent', 'manual')"),
                ((*review, '--verdict', 'PASS', '--stage', 'revew'),
                 "'revew', maybe you meant 'review'? (choose from 'review', 'filter')"),
                ((*review, '--stage', 'review', '--verdict', 'PAS'),
                 "'PAS', maybe you meant 'PASS'? (choose from 'PASS', 'FAIL')"),
                (('pr-result', *report, '--verdict', 'PASS', '--stage', 'verfy'),
                 "'verfy', maybe you meant 'verify'? (choose from 'verify', 'final')"),
                (('pr-result', *report, '--stage', 'verify', '--verdict', 'PAS'),
                 "'PAS', maybe you meant 'PASS'? (choose from 'PASS', 'FAIL', 'ENV_FAIL')")):
            with self.subTest(command[-2:]):
                self.assertIn(f'invalid choice: {says}\n', self.st(*command, code=2))


if __name__ == '__main__':
    unittest.main()
