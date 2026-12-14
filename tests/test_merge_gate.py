import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'bin'))
from merge_gate import decide  # noqa: E402

HEAD = 'a' * 40
T1, T2 = 'b' * 40, HEAD
BOT = 'devloop-app[bot]'
CFG = {
    'owner_login': 'owner', 'base_branch': 'main', 'paused': False,
    'checks': {'ci': 'test', 'codex': 'codex/build-test', 'final': 'fable/final-review',
               'task_review_1': 'devloop/review-1', 'task_review_2': 'devloop/review-2'},
    'limits': {'max_changed_lines': 100},
}
BRANCH = {'protection': {'required_status_checks': {'contexts': ['test', 'codex/build-test', 'fable/final-review']},
                         'required_pull_request_reviews': {'required_approving_review_count': 1}}}


def pr(**over):
    base = {'state': 'open', 'draft': False, 'base': {'ref': 'main'}, 'user': {'login': 'owner'},
            'head': {'sha': HEAD}, 'mergeable': True, 'mergeable_state': 'clean', 'auto_merge': None,
            'additions': 30, 'deletions': 5, 'number': 7}
    base.update(over)
    return base


def story(tasks=None):
    return {'tasks': tasks if tasks is not None else [
        {'key': 'K-2', 'status': 'done', 'head': T1}, {'key': 'K-3', 'status': 'done', 'head': T2}]}


def statuses(ok=True):
    st = 'success' if ok else 'failure'
    return {T1: {'devloop/review-1': 'success', 'devloop/review-2': 'success'},
            T2: {'devloop/review-1': 'success', 'devloop/review-2': st}}


COMMITS = [{'commit': {'committer': {'date': '2026-12-13T10:00:00Z'}}}]
APPROVED = [{'id': 1, 'user': {'login': BOT}, 'state': 'APPROVED', 'commit_id': HEAD,
             'submitted_at': '2026-12-13T10:05:00Z', 'body': 'ok'}]
RUNS = [{'name': 'test', 'status': 'completed', 'conclusion': 'success', 'completed_at': '2026-12-13T10:01:00Z'},
        {'name': 'codex/build-test', 'status': 'completed', 'conclusion': 'success', 'completed_at': '2026-12-13T10:02:00Z'},
        {'name': 'fable/final-review', 'status': 'completed', 'conclusion': 'success', 'completed_at': '2026-12-13T10:05:00Z'}]


def run(**kw):
    args = dict(cfg=CFG, story=story(), pr=pr(), commits=COMMITS, reviews=APPROVED, comments=[],
                check_runs=RUNS, combined_status={'statuses': []}, branch=BRANCH,
                task_statuses=statuses(), bot_login=BOT)
    args.update(kw)
    return decide(**args)


class MergeGateTest(unittest.TestCase):
    def test_all_green_arms(self):
        self.assertEqual(run(), ('ARM', f'{HEAD} lines=35'))

    def test_paused_and_scope(self):
        self.assertEqual(run(cfg=dict(CFG, paused=True))[0], 'DENY')
        self.assertEqual(run(pr=pr(draft=True))[0], 'DENY')
        self.assertEqual(run(pr=pr(user={'login': 'someone'}))[0], 'DENY')
        self.assertEqual(run(pr=pr(base={'ref': 'dev'}))[0], 'DENY')
        self.assertEqual(run(pr=pr(state='closed'))[0], 'DENY')

    def test_task_review_missing_holds(self):
        decision, detail = run(task_statuses=statuses(ok=False))
        self.assertEqual(decision, 'HOLD')
        self.assertIn('task_review_missing:K-3:devloop/review-2=failure', detail)

    def test_task_not_done_holds(self):
        decision, detail = run(story=story([{'key': 'K-2', 'status': 'review2', 'head': T1}]))
        self.assertEqual(decision, 'HOLD')
        self.assertIn('task_not_done:K-2', detail)

    def test_approval_on_old_head_waits(self):
        old = [dict(APPROVED[0], commit_id='c' * 40)]
        self.assertEqual(run(reviews=old), ('WAIT', 'approval_missing_on_head'))

    def test_changes_requested_on_head_holds(self):
        rv = APPROVED + [{'id': 2, 'user': {'login': BOT}, 'state': 'CHANGES_REQUESTED', 'commit_id': HEAD,
                          'submitted_at': '2026-12-13T10:06:00Z', 'body': 'no'}]
        decision, detail = run(reviews=rv)
        self.assertEqual(decision, 'HOLD')
        self.assertIn('changes_requested:review:2', detail)

    def test_pending_and_missing_checks_wait(self):
        runs = [RUNS[0], dict(RUNS[1], status='in_progress', conclusion=None)]
        decision, detail = run(check_runs=runs)
        self.assertEqual(decision, 'WAIT')
        self.assertIn('check_pending:codex/build-test', detail)
        self.assertIn('check_missing:fable/final-review', detail)

    def test_failed_check_holds(self):
        runs = [dict(RUNS[0], conclusion='failure')] + RUNS[1:]
        self.assertEqual(run(check_runs=runs), ('HOLD', 'check_failed:test'))

    def test_newest_check_run_wins(self):
        rerun = RUNS + [dict(RUNS[0], conclusion='failure', completed_at='2026-12-13T09:00:00Z')]
        self.assertEqual(run(check_runs=rerun)[0], 'ARM')

    def test_owner_comment_after_last_commit_holds_until_acked(self):
        comments = [{'id': 99, 'user': {'login': 'owner'}, 'created_at': '2026-12-13T10:10:00Z'}]
        self.assertEqual(run(comments=comments), ('HOLD', 'human_feedback:comment:99'))
        acked = story()
        acked['acked_comments'] = ['99']
        self.assertEqual(run(comments=comments, story=acked)[0], 'ARM')

    def test_bot_comment_does_not_hold(self):
        comments = [{'id': 98, 'user': {'login': BOT}, 'created_at': '2026-12-13T10:10:00Z'}]
        self.assertEqual(run(comments=comments)[0], 'ARM')

    def test_conflict_and_unknown_mergeable(self):
        self.assertEqual(run(pr=pr(mergeable=False, mergeable_state='dirty')), ('HOLD', 'conflict'))
        self.assertEqual(run(pr=pr(mergeable=None)), ('WAIT', 'mergeable_unknown'))

    def test_already_armed_waits(self):
        armed = {'merge_method': 'squash'}
        self.assertEqual(run(pr=pr(auto_merge=armed, mergeable_state='blocked')), ('WAIT', 'already_armed'))

    def test_armed_and_clean_but_open_is_stalled(self):
        armed = {'merge_method': 'squash'}
        self.assertEqual(run(pr=pr(auto_merge=armed)), ('STALLED', f'{HEAD} lines=35'))
        self.assertEqual(run(pr=pr(auto_merge=armed), review_decision='REVIEW_REQUIRED'),
                         ('HOLD', 'approval_not_counted'))

    def test_size_escalates(self):
        self.assertEqual(run(pr=pr(additions=90, deletions=20)), ('ESCALATE_SIZE', 'lines=110 cap=100'))

    def test_approval_that_github_does_not_count_holds(self):
        self.assertEqual(run(review_decision='REVIEW_REQUIRED'), ('HOLD', 'approval_not_counted'))
        self.assertEqual(run(review_decision='APPROVED')[0], 'ARM')
        self.assertEqual(run(review_decision=None)[0], 'ARM')

    def test_required_checks_fall_back_to_workplace(self):
        self.assertEqual(run(branch={})[0], 'ARM')


    def test_doc_tasks_must_be_in_the_pull_request(self):
        cfg = dict(CFG, doc_tasks={'enabled': True, 'dir': 'doc-tasks'})
        st = dict(story(), story='K-1', branch='story/K-1-points')
        files = [{'filename': 'src/a.js'}, {'filename': 'doc-tasks/K-1-points/README.md'},
                 {'filename': 'doc-tasks/K-1-points/K-2.md'}]
        self.assertEqual(run(cfg=cfg, story=st, files=files),
                         ('HOLD', 'doc_tasks_missing:doc-tasks/K-1-points/K-3.md'))
        files.append({'filename': 'doc-tasks/K-1-points/K-3.md'})
        self.assertEqual(run(cfg=cfg, story=st, files=files)[0], 'ARM')
        self.assertEqual(run(cfg=dict(cfg, doc_tasks={'enabled': False}), story=st, files=[])[0], 'ARM')

    def test_a_persons_task_blocks_only_before_the_merge(self):
        human = {'key': 'K-9', 'status': 'todo', 'owner': 'human', 'after_merge': False}
        st = story(tasks=story()['tasks'] + [human])
        self.assertEqual(run(story=st), ('HOLD', 'human_task_open:K-9'))
        st = story(tasks=story()['tasks'] + [dict(human, after_merge=True)])
        self.assertEqual(run(story=st)[0], 'ARM')
        st = story(tasks=story()['tasks'] + [dict(human, status='done')])
        self.assertEqual(run(story=st)[0], 'ARM')


if __name__ == '__main__':
    unittest.main()
