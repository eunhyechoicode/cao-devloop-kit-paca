"""Which role has a task, and the words of the next step."""
import unittest

from shared.story.flow import NextStep, acting
from shared.team.roles import Job, Lane


class ActingTest(unittest.TestCase):
    def test_after_so_many_fixes_the_hard_lane_reviews_and_filters_and_does_not_fix(self):
        for limit in (1, 3):
            for fixes in range(5):
                hard = '-hard' if fixes >= limit else ''
                self.assertEqual([acting({'limits': {'hard_lane_after_fixes': limit}},
                                         {'lane': Lane.NORMAL, 'rounds': fixes}, job) for job in Job],
                                 ['devloop-developer', f'devloop-reviewer{hard}', f'devloop-filter{hard}'],
                                 (limit, fixes))


class NextStepTest(unittest.TestCase):
    def test_the_words_are_those_that_the_conductors_playbook_reads(self):
        self.assertEqual(sorted(NextStep), [
            'AFTER_MERGE', 'ALL_DONE', 'ARMED', 'BLOCKED', 'CLOSE', 'CLOSED', 'DISARM', 'FINAL_REVIEW', 'FIX_NEEDED',
            'GATE', 'NEXT', 'PLAN', 'REFRESH_DOCS', 'REPORT', 'SYNC_FIRST', 'VERIFY', 'VERIFY_SENT', 'WAIT_HUMAN'])


if __name__ == '__main__':
    unittest.main()
