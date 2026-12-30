"""devloop-pr-watch understands each word that CAO has for the status of a terminal, and one that it does not know."""
import unittest
from datetime import datetime, timedelta, timezone

from services.pr_watch.health import evaluate

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
AN_HOUR_AGO = (NOW - timedelta(hours=1)).isoformat()
# What CAO says -> what is found when it says so for an hour, with a request that has no answer
WORDS = {'idle': ['idle_no_report'], 'completed': ['idle_no_report'], 'processing': ['processing_stall'],
         'waiting_user_answer': ['waiting_user'], 'error': ['error'], 'unknown': ['status_unknown'],
         None: ['status_unknown'], 'a new word': []}


class TerminalStatusTest(unittest.TestCase):
    def test_each_word_is_understood_and_remembered_as_it_is(self):
        request = {'sender_id': 'c0', 'created_at': AN_HOUR_AGO, 'status': 'delivered', 'message': 'TASK K-2'}
        for word, kinds in WORDS.items():
            with self.subTest(word):
                remembered = {'gen': 1, 'status': word or 'unknown', 'since': AN_HOUR_AGO}
                findings, snapshots = evaluate(
                    {'devloop-developer': 'd0', 'devloop-conductor': 'c0'},
                    {'d0': {'status': word, 'output_generation': 1}, 'c0': {'status': 'processing'}},
                    {'devloop-developer': [request]}, {}, None, {'devloop-developer': remembered}, NOW,
                    {'idle_no_report_seconds': 600, 'processing_stall_seconds': 900})
                self.assertEqual([finding['kind'] for finding in findings], kinds)
                self.assertEqual(snapshots['devloop-developer'], remembered)


if __name__ == '__main__':
    unittest.main()
