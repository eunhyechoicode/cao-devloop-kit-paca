"""A person sets the Story to Refinement on the board: devloop story stops it, and what lets it go on."""
import json
import unittest

from tests.helpers.paca import DANA
from tests.helpers.story import OpenStoryCase, S, sha


class RefinementTest(OpenStoryCase):
    def stopped(self, *cmd):
        """A person sets the Story to Refinement, and this command finds it."""
        self.move(S, 'Refinement')
        self.written()
        out = self.st(*cmd or ('sync',), code=11)
        self.assertIn(f"BLOCKED {S} reason=REFINEMENT a person set it to 'Refinement' on the board; it goes on when a "
                      "person sets it to 'In Progress' again", out)
        self.hands_nothing_over(out)

    def hands_nothing_over(self, out):
        self.assertNotRegex(out, r' to=|(?m:^VERIFY )')

    def go_on(self, status='In Progress'):
        self.move(S, status)
        self.assertIn(f'RESUMED {S} reason=REFINEMENT', self.st('sync'))

    def test_whatever_finds_a_persons_refinement_stops_and_writes_nothing(self):
        bug = ('task', '--task', 'APPAI-458', '--status', 'implementing', '--lane', 'normal')
        for cmd, later in ((('sync',), []), (bug, [('APPAI-458', 'In Progress'), ('APPAI-458', 'devloop-developer')]),
                           (('verify', '--head', sha(20)), [(S, 'Review')]),
                           (('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk', '--ask', DANA),
                            [(S, self.QUESTION), (S, 'Dana', 'devloop-conductor')])):
            with self.subTest(cmd[0]):
                self.setUp()
                self.build()
                if cmd == bug:
                    self.add('APPAI-458', 'Bug')
                    self.st('sync')
                self.stopped(*cmd)
                before = self.record()
                self.assertTrue(self.next().startswith('BLOCKED reason=REFINEMENT'))
                for step in (('verify', '--head', sha(20)), bug if cmd == bug else ('resume', '--note', 'n')):
                    self.assertIn('REFUSED', self.st(*step, code=1))
                self.assertEqual(self.record(), before)
                self.assertIn('reason=REFINEMENT', self.st('sync'))              # still there: no conflict, no news
                self.assertEqual(self.record()['blocked'], before['blocked'])
                self.assertEqual((self.written(), self.status(), before['state']), ([], 'Refinement', 'pr'))
                self.go_on()
                self.assertEqual(self.written(), later)                               # what was recorded meanwhile

    def test_only_the_status_that_the_record_has_lets_the_story_go_on(self):
        for lost, back in ((False, 'In Progress'), (False, 'Review'), (True, 'In Progress'), (True, 'Review')):
            with self.subTest(lost=lost, back=back):                                  # the write of Review before it
                self.setUp()
                self.build()
                if lost:
                    self.server.lose = lambda paca: None
                    self.st('verify', '--head', sha(20))
                    self.works()
                self.stopped(*() if lost else ('verify', '--head', sha(20)))
                self.move(S, 'Todo')
                self.assertIn(f'STATUS_BEHIND {S} is Todo', self.st('sync', code=10))
                self.assertTrue(self.next().startswith('BLOCKED reason=REFINEMENT'))
                self.go_on(back)
                self.assertEqual((self.status(), self.record()['blocked']), ('Review', None))
                went_out = 'VERIFY_SENT' if lost else 'VERIFY'
                self.assertTrue(self.next().startswith(f'{went_out} pr=7'))

    def test_a_stopped_story_records_a_step_and_hands_nothing_over(self):
        task = ('task', '--task', 'APPAI-458', '--status')
        self.build()
        self.add('APPAI-458', 'Bug')
        self.st('sync')
        self.st(*task, 'implementing', '--lane', 'normal')
        for step, to in ((('review', '--base', sha(20), '--head', sha(21)), 'devloop-reviewer'),
                         (('filter',), 'devloop-filter')):
            self.stopped()
            out = self.st(*task, *step)
            self.hands_nothing_over(out)
            self.assertIn(f'RECORDED {S} hand nothing over now', out)
            self.go_on()
            self.assertIn(f'NEXT APPAI-458 status={step[0]} rounds=0 lane=normal to={to} ', self.next())
            self.st('review', '--task', 'APPAI-458', '--stage', 'review', '--verdict', 'PASS', '--head', sha(21),
                    '--report', 'r')

    def test_each_of_two_stops_ends_by_its_own(self):
        for answer_first in (True, False):
            with self.subTest(answer_first=answer_first):
                self.setUp()
                self.ask()
                self.stopped()
                if not answer_first:
                    self.go_on()
                    self.assertIn('BLOCKED reason=HUMAN_DECISION', self.next())
                    self.assertIn('waits for an answer', self.st('resume', '--note', 'n', code=1))
                self.comment(DANA)
                self.assertIn('answer=comment', self.st('resume', '--note', 'n'))
                if answer_first:
                    self.assertEqual((self.next().split()[1], self.written()), ('reason=REFINEMENT', []))
                    self.assertNotIn('question', json.dumps(self.record()['blocked']))
                    self.assertIn('is stopped on the board', self.st('resume', '--note', 'n', code=1))
                    self.go_on()
                self.assertEqual((self.record()['blocked'], self.written()), (None, [(S, 'devloop-conductor')]))
        self.stopped()
        self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'disk full')
        self.assertIn('reason=REFINEMENT', self.next())
        self.go_on()
        self.assertIn('reason=INFRASTRUCTURE', self.next())
        self.st('resume', '--note', 'n')

    def test_a_stopped_story_can_be_given_up_and_is_still_stopped_after_a_merge(self):
        for why in ('HUMAN_DECISION: not wanted', 'REFINEMENT: a person set it to'):
            self.setUp()
            self.stopped()
            if why.startswith('HUMAN'):
                self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'not wanted')
            self.give_up()
            [(key, text)] = self.written()
            self.assertTrue(text.startswith(f'The team gives this Story up. {why}'), text)
            self.assertEqual((key, self.status(), self.next()), (S, 'Refinement', 'CLOSED abandoned'))
        self.setUp()
        self.build()
        self.stopped()
        self.merged = True
        self.st('merged')
        self.assertTrue(self.next().startswith('BLOCKED reason=REFINEMENT'))
        self.go_on()
        self.assertEqual(self.next(), 'REPORT result')
        self.merged = False


if __name__ == '__main__':
    unittest.main()
