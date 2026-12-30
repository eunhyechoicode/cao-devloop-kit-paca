"""The merge gate and devloop-pr-watch make the same of what GitHub says about the checks of a commit."""
import unittest
from unittest import mock

from services.pr_watch.github_poll import snapshot
from shared.github.checks import newest_check_results

# (the status of a run, its conclusion) -> its result, and the state of a commit status -> its result
RUNS = {('completed', 'success'): 'success', ('completed', 'neutral'): 'success', ('completed', 'skipped'): 'success',
        ('completed', 'cancelled'): 'failure', ('completed', 'a new word'): 'failure',
        ('in_progress', None): 'pending', ('a new word', 'success'): 'pending'}
COMMIT_STATES = {'success': 'success', 'pending': 'pending', 'error': 'failure', 'a new word': 'failure'}


class ChecksTest(unittest.TestCase):
    def test_the_gate_and_the_poll_read_each_word_alike(self):
        runs = [{'name': f'{status} {conclusion}', 'status': status, 'conclusion': conclusion}
                for status, conclusion in RUNS]
        combined = {'statuses': [{'context': state, 'state': state} for state in COMMIT_STATES]}
        results = {**{run['name']: result for run, result in zip(runs, RUNS.values())}, **COMMIT_STATES}
        self.assertEqual(newest_check_results(runs, combined), results)
        answers = {'pulls/7': {'head': {'sha': 'a'}}, 'commits/a/status': combined,
                   'commits/a/check-runs?per_page=100': {'check_runs': runs}}
        github = mock.Mock(get=lambda path, paginate=False: answers.get(path, []))
        with mock.patch('services.pr_watch.github_poll.review_facts', return_value=(None, None)):
            self.assertEqual(snapshot(github, 7, {'owner_login': 'owner'}, 'bot', [])['checks'], results)

    def test_a_commit_status_counts_before_a_run_of_the_same_name(self):
        runs = [{'name': 'test', 'status': 'completed', 'conclusion': 'failure'}]
        combined = {'statuses': [{'context': 'test', 'state': 'success'}]}
        self.assertEqual(newest_check_results(runs, combined), {'test': 'success'})

    def test_a_check_without_a_name_and_a_null_combined_answer_are_errors(self):
        for what, runs, combined, error in (('run', [{'status': 'completed'}], {}, KeyError),
                                            ('status', [], {'statuses': [{'state': 'success'}]}, KeyError),
                                            ('null', [], None, AttributeError)):
            with self.subTest(what), self.assertRaises(error):
                newest_check_results(runs, combined)


if __name__ == '__main__':
    unittest.main()
