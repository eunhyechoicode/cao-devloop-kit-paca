"""How decide() puts the conditions together: which one answers, and in which order the reasons are named."""
import unittest

from commands.gate.decision import decide

HEAD, OLD = 'a' * 40, 'b' * 40
CFG = {'owner_login': 'owner', 'base_branch': 'main', 'limits': {'max_changed_lines': 100},
       'checks': {'ci': 'test', 'final': 'final', 'policy': 'policy', 'task_review': 'review', 'task_filter': 'filter'},
       'doc_tasks': {'enabled': True}, 'merge_policy': {'manual_approval_label': 'wait', 'approvers': ['lead']}}
PULL = {'state': 'open', 'base': {'ref': 'main'}, 'user': {'login': 'owner'}, 'head': {'sha': HEAD}, 'mergeable': True,
        'additions': 200, 'labels': [{'name': 'wait'}]}
APP_APPROVAL = {'id': 1, 'user': {'login': 'app'}, 'state': 'APPROVED', 'commit_id': HEAD}


def answer(cfg=CFG, story=None, pr=PULL, reviews=(APP_APPROVAL,), check_runs=(), **more):
    commits = [{'sha': HEAD, 'commit': {'committer': {'date': '2026-12-13T10:00:00Z'}}}]
    decision, detail = decide(cfg, story or {'story': 'K-1'}, pr, commits, reviews, more.pop('comments', []), check_runs,
                              {}, {}, more.pop('task_statuses', {}), 'app', **more)
    return decision, detail.split(' ')


class DecisionTest(unittest.TestCase):
    def test_the_first_condition_for_deny_answers(self):
        story, pull = {'state': 'abandoned'}, dict(PULL, state='closed', draft=True, base={'ref': 'dev'}, user=None)
        for mend, reason in (({}, 'state=closed'), ({'state': 'open'}, 'draft'), ({'draft': False}, 'base=dev'),
                             ({'base': {'ref': 'main'}}, 'author=None'), ({'user': {'login': 'owner'}}, 'story_closed')):
            pull.update(mend)
            self.assertEqual(answer(story=story, pr=pull), ('DENY', [reason]))
        self.assertEqual(answer(story=story, pr=None), ('DENY', ['no_pull_request']))
        self.assertEqual(answer(dict(CFG, paused=True), story, None), ('DENY', ['paused']))

    def test_every_reason_to_hold_is_named_once_and_in_order(self):
        story = {'story': 'K-1', 'state': 'odd', 'armed': {'head': HEAD}, 'blocked': {'reason': 'DEPENDENCY'}, 'tasks': [
            {'key': 'K-2', 'status': 'done', 'head': OLD}, {'key': 'K-3', 'status': 'todo', 'owner': 'human'},
            {'key': 'K-4', 'status': 'fixing'}]}
        change_request = {'id': 2, 'user': {'login': 'lead'}, 'state': 'CHANGES_REQUESTED', 'commit_id': OLD}
        self.assertEqual(answer(
            story=story, pr=dict(PULL, mergeable=False), reviews=[APP_APPROVAL, change_request],
            comments=[{'id': 9, 'user': {'login': 'owner'}, 'created_at': '2026-12-13T11:00:00Z'}],
            check_runs=[{'name': 'test', 'status': 'completed', 'conclusion': 'failure'}],
            review_decision='REVIEW_REQUIRED', files=[], unreviewed=[(OLD, ['late.py'])],
            link_holds=['board:NEW:K-8', 'board:NEW:K-8']), ('HOLD', [
                'unknown_state:odd:allowed=tasks,pr,merged,abandoned', 'board:NEW:K-8', 'auto_merge_turned_off',
                'story_blocked:DEPENDENCY', 'task_commit_not_in_pr:K-2', 'task_review_missing:K-2:review=none',
                'task_review_missing:K-2:filter=none', 'human_task_open:K-3', 'task_not_done:K-4',
                'doc_tasks_missing:doc-tasks/K-1/README.md,K-2.md,K-3.md,K-4.md',
                f'unreviewed_changes:late.py:since={OLD}', 'human_feedback:comment:9', 'changes_requested:review:2',
                'approval_not_counted', 'check_failed:test', 'conflict', 'policy_check_not_required:policy']))

    def test_the_reasons_to_hold_that_exclude_one_of_these(self):
        nobody = dict(CFG, merge_policy={'manual_approval_label': 'wait'})
        self.assertEqual(answer(nobody, review_decision='CHANGES_REQUESTED', files=[]), ('HOLD', [
            'story_has_no_tasks', 'doc_tasks_missing:doc-tasks/K-1/README.md', 'changes_requested:github',
            'approval_label_without_approvers']))

    def test_every_reason_to_wait_is_named_in_order(self):
        story = {'story': 'K-1', 'tasks': [{'key': 'K-2', 'status': 'done', 'head': HEAD}]}
        self.assertEqual(answer(story=story, pr=dict(PULL, mergeable=None, additions=1), reviews=[],
                                check_runs=[{'name': 'test', 'status': 'queued'}],
                                task_statuses={HEAD: {'review': 'failure', 'filter': 'success'}}),
                         ('WAIT', ['approval_missing_on_head', 'check_pending:test', 'check_missing:final',
                                   'mergeable_unknown']))


if __name__ == '__main__':
    unittest.main()
