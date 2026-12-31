"""How a Story stops and goes on: block, resume and the round limits of devloop story."""
import unittest
from unittest import mock

from shared.paca.api import Paca
from shared.story.records import write_auto_merge, write_auto_merge_off_by_person
from tests.helpers.paca import DANA
from tests.helpers.story import S, StoryCase, TaskUnderWayCase, sha


class StopTest(StoryCase):
    def test_each_step_comes_back_to_where_it_stopped(self):
        self.to_pull_request()
        steps = ((lambda: None, 'In Progress', 'in_progress'),
                 (lambda: self.st('verify', '--head', sha(20)), 'Review', 'review'),
                 (lambda: self.result('verify', 'PASS', sha(20)), 'Review', 'review'))
        for act, name, resume in steps:
            act()
            self.written()
            self.st('block', '--reason', 'DEPENDENCY', '--note', 'waits for APPAI-1')
            self.assertEqual(self.record()['state'], 'pr')       # devloop-pr-watch keeps watching
            self.assertTrue(self.next().startswith(f'BLOCKED reason=DEPENDENCY resume={resume} '))
            self.st('resume', '--note', 'it arrived')
            self.assertEqual((self.status(), self.written()), (name, []))
            self.st('sync')

    def test_a_second_reason_keeps_the_first_way_back(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'disk full')
        self.result('verify', 'FAIL', sha(20))                   # so the way back is not the present status
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
        self.assertIn('reason=HUMAN_DECISION resume=in_progress', self.next())

    def test_a_result_that_arrives_during_a_stop_moves_the_way_back(self):
        for verdict, then in (('PASS', 'Review'), ('FAIL', 'In Progress')):
            with self.subTest(verdict):
                self.setUp()
                self.to_pull_request()
                self.st('verify', '--head', sha(20))
                self.st('block', '--reason', 'AGENT_FAILURE', '--note', 'n')
                self.result('verify', verdict, sha(20))
                self.assertEqual(self.status(), 'Review')        # a stopped Story keeps its status
                self.st('resume', '--note', 'n')
                self.assertEqual(self.status(), then)
                self.st('sync')
        self.st('verify', '--head', sha(20))
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n')
        self.result('verify', 'FAIL', sha(20))
        self.st('close', '--result', 'abandoned')
        self.assertEqual(self.status(), 'Refinement')                            # given up: the result moves nothing

    def test_a_broken_build_machine_costs_no_round_and_needs_no_commit(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.result('verify', 'ENV_FAIL', sha(20))
        self.assertIn('REFUSED ENV_FAIL is only for', self.result('final', 'ENV_FAIL', sha(20), code=1))
        self.assertEqual([pr_result['stage'] for pr_result in self.record()['pr_results']], ['verify'])
        self.assertEqual((self.status(), self.record()['pr_rounds']), ('Review', 0))
        self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'no network')
        self.st('resume', '--note', 'back')
        self.assertEqual(self.status(), 'Review')
        self.st('sync')
        self.assertTrue(self.next().startswith('VERIFY pr=7'))

    def test_the_round_limit_stops_the_story_until_a_person_allows_more(self):
        self.open()
        self.add('APPAI-457')
        self.st('sync')
        self.st('planned')
        self.st('task', '--task', 'APPAI-457', '--status', 'implementing', '--lane', 'normal')
        for n in (2, 3, 4, 5):   # the first commit and three fixes: the filter fails each of them
            self.st('task', '--task', 'APPAI-457', '--status', 'review', '--base', sha(1), '--head', sha(n))
            self.st('review', '--task', 'APPAI-457', '--stage', 'review', '--verdict', 'PASS', '--head', sha(n), '--report', 'r')
            self.st('task', '--task', 'APPAI-457', '--status', 'filter')
            self.st('review', '--task', 'APPAI-457', '--stage', 'filter', '--verdict', 'FAIL', '--head', sha(n), '--report', 'r')
            out = self.st('task', '--task', 'APPAI-457', '--status', 'fixing', code=4 if n == 5 else 0)
        self.assertIn('LIMIT_EXCEEDED task_review_rounds=4 limit=3', out)
        self.assertIn('FINAL_CHECK', out)
        task, stop = self.record()['tasks'][0], self.record()['blocked']
        self.assertEqual((task['status'], task['rounds']), ('filter', 3))             # the fourth fix is not recorded
        self.assertEqual((self.status(), stop['reason'], stop['step']), ('In Progress', 'RETRY_LIMIT', 'APPAI-457:filter'))
        self.assertTrue(self.next().startswith('BLOCKED reason=RETRY_LIMIT'))
        self.st('task', '--task', 'APPAI-457', '--status', 'fixing', code=1)
        with mock.patch('shared.story.records.time_text', return_value='2030-01-01T00:00:00Z'):
            # The conductor's final check replaces the note of the same stop: one alert, not two.
            self.st('block', '--reason', 'RETRY_LIMIT', '--note', 'the same finding three times: split the task')
            again = self.record()['blocked']
            self.assertEqual(again, dict(stop, note='the same finding three times: split the task',
                                         reason_comments=again['reason_comments']))
            self.st('resume', '--note', 'no more rounds')
            self.st('task', '--task', 'APPAI-457', '--status', 'fixing', code=4)      # stopped again at once
        self.assertEqual(self.record()['blocked']['at'], '2030-01-01T00:00:00Z')      # a new stop, a new alert
        self.assertEqual(self.record()['tasks'][0]['rounds'], 3)
        self.st('resume', '--note', 'two more', '--more-rounds', '2')
        self.assertIn('to=devloop-developer', self.st('task', '--task', 'APPAI-457', '--status', 'fixing'))
        self.assertEqual(self.record()['tasks'][0]['rounds'], 4)

    def test_the_pull_request_round_limit_stops_the_story_too(self):
        self.to_pull_request()
        for n in range(4):
            self.st('verify', '--head', sha(20))
            out = self.result('verify', 'FAIL', sha(20), code=4 if n == 3 else 0)
        self.assertIn('LIMIT_EXCEEDED pr_fix_rounds=4 limit=3', out)
        self.assertIn('FINAL_CHECK', out)
        self.assertEqual((self.status(), self.record()['blocked']['reason']), ('Review', 'RETRY_LIMIT'))
        self.st('verify', '--head', sha(20), code=1)
        self.st('resume', '--note', 'one more', '--more-rounds', '1')
        self.assertEqual(self.status(), 'In Progress')

    def test_fix_after_arming_asks_to_turn_auto_merge_off(self):
        self.to_pull_request()
        self.to_gate()
        write_auto_merge(self.cfg, S, sha(20))
        self.assertIn('DISARM', self.result('final', 'FAIL', sha(20)))
        self.assertTrue(self.next().startswith('DISARM'))         # until the gate has really done it
        write_auto_merge(self.cfg, S, None)
        self.assertTrue(self.next().startswith('FIX_NEEDED'))

    def test_stopping_or_giving_up_an_armed_story_turns_auto_merge_off_first(self):
        self.to_pull_request()
        self.to_gate()
        write_auto_merge(self.cfg, S, sha(20))
        self.assertIn('DISARM', self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n'))
        self.assertIn('then: BLOCKED', self.next())
        self.assertIn('REFUSED auto-merge is on', self.st('close', '--result', 'abandoned', code=1))
        write_auto_merge(self.cfg, S, None)
        self.assertTrue(self.next().startswith('BLOCKED'))
        self.st('close', '--result', 'abandoned')

    def test_auto_merge_a_person_switched_off_needs_their_word(self):
        self.to_pull_request()
        self.to_gate()
        write_auto_merge(self.cfg, S, sha(20))
        write_auto_merge_off_by_person(self.cfg, S, sha(20))
        for reason in ('DEPENDENCY', 'HUMAN_DECISION'):           # an answer to another question
            self.st('block', '--reason', reason, '--note', 'n')
            self.st('resume', '--note', 'n')
            self.assertEqual(self.record()['auto_merge_off']['head'], sha(20))
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'you switched auto-merge off: may it merge?')
        self.st('resume', '--note', 'yes', '--merge-allowed')
        self.assertNotIn('auto_merge_off', self.record())

    def test_a_closed_story_takes_no_more_changes(self):
        self.to_pull_request()
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'given up')
        self.st('close', '--result', 'abandoned')
        for args in (('resume', '--note', 'n'), ('block', '--reason', 'DEPENDENCY', '--note', 'n'), ('sync',)):
            self.assertIn('is closed', self.st(*args, code=1))
        self.assertEqual(self.next(), 'CLOSED abandoned')

    def test_reviews_count_only_for_the_range_they_were_given(self):
        self.to_pull_request()
        self.add('APPAI-460', 'Bug')
        self.st('sync')
        key = ('task', '--task', 'APPAI-460', '--status')
        self.st(*key, 'implementing', '--lane', 'normal')
        self.st(*key, 'review', '--base', sha(20), '--head', sha(30))
        for stage in ('review', 'filter'):
            self.st('review', '--task', 'APPAI-460', '--stage', stage, '--verdict', 'PASS', '--head', sha(30), '--report', 'r')
        self.st(*key, 'done', '--base', sha(10), code=1)
        self.st(*key, 'review', '--base', sha(10), '--head', sha(30))       # wider than what they saw
        self.assertIn('review, filter PASS missing', self.st(*key, 'done', code=1))

    def test_next_shows_what_was_said_about_the_present_commit(self):
        self.open()
        self.add('APPAI-457')
        self.st('sync')
        self.st('planned')
        task = ('task', '--task', 'APPAI-457', '--status')
        self.st(*task, 'implementing', '--lane', 'normal')
        self.st(*task, 'review', '--base', sha(9), '--head', sha(10))
        self.assertNotIn('review=', self.next())
        self.st('review', '--task', 'APPAI-457', '--stage', 'review', '--verdict', 'FAIL', '--head', sha(10), '--report', 'r')
        self.st(*task, 'filter')
        self.assertIn('status=filter rounds=0 lane=normal to=devloop-filter review=FAIL',
                      self.next())      # also after a restart
        self.st('review', '--task', 'APPAI-457', '--stage', 'filter', '--verdict', 'FAIL', '--head', sha(10), '--report', 'r')
        self.assertIn('review=FAIL filter=FAIL', self.next())
        self.assertIn('rounds=1', self.st(*task, 'fixing'))
        self.st(*task, 'review', '--head', sha(11))
        self.assertNotIn('review=', self.next())                             # nobody looked at the new head yet

    def test_a_request_that_died_with_its_agent_is_sent_again(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.st('block', '--reason', 'AGENT_FAILURE', '--note', 'codex is gone')
        self.st('resume', '--note', 'it is back')
        self.st('sync')
        self.assertTrue(self.next().startswith('VERIFY pr=7'))


class StopIsSavedFirstTest(TaskUnderWayCase):
    """The merge gate without the lock on the records reads the saved record. So a stop is in it before the command that
    began the stop asks Paca for anything."""

    def requests_of(self, command):
        """[(method, reason of the stop in the saved record at that moment, or None)] for each request to Paca that the
        command makes."""
        requests, real = [], Paca._call

        def call(paca, method, *args, **kwargs):
            requests.append((method, (self.record().get('blocked') or {}).get('reason')))
            return real(paca, method, *args, **kwargs)
        with mock.patch.object(Paca, '_call', call):
            command()
        return requests

    def test_block_saves_the_stop_before_it_asks_paca(self):
        for ask in ((), ('--ask', DANA)):       # the first request is for the comment, or for the question
            with self.subTest(ask=ask):
                self.setUp()
                self.started()
                requests = self.requests_of(lambda: self.st('block', '--reason', 'DEPENDENCY', '--note', 'n', *ask))
                self.assertEqual({reason for _, reason in requests}, {'DEPENDENCY'})

    def test_a_round_limit_saves_the_stop_before_it_asks_paca(self):
        self.started()
        self.cfg['limits']['task_review_rounds'] = 0
        self.to_review()
        requests = self.requests_of(
            lambda: self.st('task', '--task', 'APPAI-457', '--status', 'fixing', code=4))
        self.assertEqual({reason for _, reason in requests}, {'RETRY_LIMIT'})

    def test_a_refused_write_saves_the_stop_before_it_asks_paca_again(self):
        self.started()
        self.answer_writes_with(403, b'forbidden')
        requests = self.requests_of(lambda: self.to_review(code=11))
        refused = [method for method, _ in requests].index('PATCH')
        self.assertEqual({reason for _, reason in requests[:refused + 1]}, {None})
        self.assertEqual({reason for _, reason in requests[refused + 1:]}, {'INFRASTRUCTURE'})


if __name__ == '__main__':
    unittest.main()
