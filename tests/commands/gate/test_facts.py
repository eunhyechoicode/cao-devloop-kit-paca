"""What the merge gate asks GitHub and the board for, in which order, and under which name decide() gets each answer."""
import unittest
from unittest import mock

from commands.gate.facts import fetch_facts

FIRST, SECOND, HEAD = 'b' * 40, 'c' * 40, 'a' * 40
STORY = {'pr': 7, 'tasks': [{'key': 'K-2', 'status': 'done', 'base': 'm', 'head': FIRST},
                            {'key': 'K-3', 'status': 'done', 'base': 'm', 'head': FIRST},
                            {'key': 'K-4', 'status': 'done', 'base': FIRST, 'head': SECOND}, {'key': 'K-5'}]}
PULL = {'state': 'open', 'head': {'sha': HEAD}}
# In the order in which they are asked for: the request, or the function that asks, and its answer.
ANSWERS = {
    'pulls/7': PULL,
    'pulls/7/commits': [{'sha': FIRST}, {'sha': SECOND}, {'sha': HEAD}],
    'pulls/7/reviews': ['a review'],
    'issues/7/comments': ['a comment'],
    'issues/7/events': ['an event'],
    f'commits/{HEAD}/check-runs?per_page=100': {'check_runs': ['a run']},
    f'commits/{HEAD}/status': {'statuses': ['a status']},
    'branches/main': {'protection': 'of main'},
    f'commits/{FIRST}/status': {'statuses': [{'context': 'devloop/review', 'state': 'failure'}]},
    f'commits/{SECOND}/status': {'statuses': [{'context': 'devloop/review', 'state': 'success'}]},
    f'compare/{SECOND}...{HEAD}': {'files': [{'filename': 'late.py'}]},
    'compare/main...m': {'files': [], 'merge_base_commit': {'sha': 'm'}},
    'review_facts': ('APPROVED', True),
    'pulls/7/files?per_page=100': ['a file'],
    'board_differences': ['board:NEW:K-9']}
ALL_PAGES = {'pulls/7/commits', 'pulls/7/reviews', 'issues/7/comments', 'issues/7/events', 'pulls/7/files?per_page=100'}


class FactsTest(unittest.TestCase):
    def fetch(self, **pull):
        """([(what was asked, whether for all pages)], one after the other, the facts)"""
        asked = []

        def answer(request, paginate=False):
            asked.append((request, paginate))
            return {**ANSWERS, 'pulls/7': {**PULL, **pull}}[request]
        github = mock.Mock(get=answer, bot_login='bot')
        with mock.patch('shared.github.approvals.review_facts', lambda *_: answer('review_facts')), \
                mock.patch('commands.gate.facts.board_differences', lambda *_: answer('board_differences')):
            return asked, fetch_facts({'base_branch': 'main'}, github, STORY)

    def test_everything_is_asked_for_once_and_the_board_last(self):
        asked, facts = self.fetch()
        self.assertEqual(asked, [(request, request in ALL_PAGES) for request in ANSWERS])
        self.assertEqual(facts, {
            'pr': PULL, 'commits': ANSWERS['pulls/7/commits'], 'reviews': ['a review'], 'comments': ['a comment'],
            'label_events': ['an event'], 'check_runs': ['a run'], 'combined_status': {'statuses': ['a status']},
            'branch': {'protection': 'of main'},
            'task_statuses': {FIRST: {'devloop/review': 'failure'}, SECOND: {'devloop/review': 'success'}},
            'unreviewed': [(SECOND, ['late.py']), ('m', [])], 'review_decision': 'APPROVED', 'app_counts': True,
            'files': ['a file'], 'bot_login': 'bot', 'link_holds': ['board:NEW:K-9']})

    def test_of_a_pull_request_that_is_not_open_nothing_else_is_asked(self):
        asked, facts = self.fetch(state='closed')
        self.assertEqual((asked, facts['pr']['state']), ([('pulls/7', False)], 'closed'))


if __name__ == '__main__':
    unittest.main()
