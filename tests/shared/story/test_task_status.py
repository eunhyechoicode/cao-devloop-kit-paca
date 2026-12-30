"""Which role has a task."""
import unittest

from shared.story.task_status import acting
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


if __name__ == '__main__':
    unittest.main()
