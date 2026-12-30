"""The words of the next step."""
import unittest

from shared.story.next_step import NextStep


class NextStepTest(unittest.TestCase):
    def test_the_words_are_those_that_the_conductors_playbook_reads(self):
        self.assertEqual(sorted(NextStep), [
            'AFTER_MERGE', 'ALL_DONE', 'ARMED', 'BLOCKED', 'CLOSE', 'CLOSED', 'DISARM', 'FINAL_REVIEW', 'FIX_NEEDED',
            'GATE', 'NEXT', 'PLAN', 'REFRESH_DOCS', 'REPORT', 'SYNC_FIRST', 'VERIFY', 'VERIFY_SENT', 'WAIT_HUMAN'])


if __name__ == '__main__':
    unittest.main()
