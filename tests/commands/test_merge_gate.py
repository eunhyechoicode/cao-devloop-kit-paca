import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from commands.gate.auto_merge import gh_pr
from commands.gate.decision import decide
from commands.gate.facts import board_differences, comparer, unreviewed_ranges
from commands.gate.turn_off_without_records_lock import turn_off_without_records_lock
from commands.merge_gate import main
from shared.connections import LOCK_SECONDS, TURN_OFF_SECONDS, TURN_OFF_WITHOUT_RECORDS_SECONDS
from shared.github.merge_decision import AUTO_MERGE_IS_NOT_ON
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.story.kept_turn_off import keep_turn_off, read_kept_turn_off
from shared.story.records import (RecordInUse, auto_merge_locked, record_path, records_locked, write_auto_merge,
                                  write_record)
from tests.helpers.story import S, StoryCase, sha
from tests.helpers.paca import DANA

HEAD = 'a' * 40
LOOK = 'autoMergeRequest,headRefOid,state'     # the last word of the call of gh that looks at auto-merge
AUTO_MERGE_ON = json.dumps({'autoMergeRequest': {'mergeMethod': 'SQUASH'}, 'headRefOid': HEAD, 'state': 'OPEN'})
T1, T2 = 'b' * 40, HEAD   # K-2 was reviewed on T1, K-3 on the head
BOT = 'devloop-app[bot]'
CFG = {
    'owner_login': 'owner', 'base_branch': 'main', 'paused': False,
    'checks': {'ci': 'test', 'codex': 'codex/build-test', 'final': 'fable/final-review',
               'task_review': 'devloop/review', 'task_filter': 'devloop/review-filter'},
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
    """ok=False: the filter kept a blocker on K-3's commit."""
    st = 'success' if ok else 'failure'
    return {T1: {'devloop/review': 'success', 'devloop/review-filter': 'success'},
            T2: {'devloop/review': st, 'devloop/review-filter': st}}


COMMITS = [{'sha': T1, 'commit': {'committer': {'date': '2026-12-13T09:50:00Z'}}},
           {'sha': HEAD, 'commit': {'committer': {'date': '2026-12-13T10:00:00Z'}}}]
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

    def test_a_story_that_was_given_up_is_never_armed(self):
        self.assertEqual(run(story=dict(story(), state='abandoned')), ('DENY', 'story_closed'))

    def test_task_review_missing_holds(self):
        decision, detail = run(task_statuses=statuses(ok=False))
        self.assertEqual(decision, 'HOLD')
        self.assertIn('task_review_missing:K-3:devloop/review-filter=failure', detail)

    def test_the_filters_pass_decides_and_the_review_must_be_there(self):
        filtered = statuses(ok=False)
        filtered[T2]['devloop/review-filter'] = 'success'   # the review failed on K-3's commit, the filter dropped it
        self.assertEqual(run(task_statuses=filtered)[0], 'ARM')
        del filtered[T2]['devloop/review-filter']
        self.assertIn('task_review_missing:K-3:devloop/review-filter=none', run(task_statuses=filtered)[1])
        filtered[T2]['devloop/review-filter'] = 'success'
        del filtered[T2]['devloop/review']   # the filter cannot stand in for a review that never ran
        self.assertIn('task_review_missing:K-3:devloop/review=none', run(task_statuses=filtered)[1])
        filtered[T2]['devloop/review'] = 'pending'
        self.assertIn('task_review_missing:K-3:devloop/review=pending', run(task_statuses=filtered)[1])

    def test_task_not_done_holds(self):
        decision, detail = run(story=story([{'key': 'K-2', 'status': 'filter', 'head': T1}]))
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

    def test_a_commit_status_counts_before_a_run_of_the_same_name(self):
        runs, passed = [dict(RUNS[0], conclusion='failure'), *RUNS[1:]], {'context': 'test', 'state': 'success'}
        self.assertEqual(run(check_runs=runs, combined_status={'statuses': [passed]})[0], 'ARM')

    def test_checks_without_a_name_and_a_null_combined_answer_change_nothing(self):
        for what, runs, combined in (
                ('run', [*RUNS, {'status': 'completed', 'conclusion': 'failure'}], {'statuses': []}),
                ('status', RUNS, {'statuses': [{'state': 'failure'}]}),
                ('null', RUNS, None)):
            with self.subTest(what):
                self.assertEqual(run(check_runs=runs, combined_status=combined), ('ARM', f'{HEAD} lines=35'))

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
        self.assertEqual(run(review_decision='REVIEW_REQUIRED', app_counts=True),
                         ('WAIT_HUMAN_APPROVAL', f'{HEAD} branch_protection'))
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

    def test_code_changed_after_the_last_task_review_holds(self):
        cfg = dict(CFG, doc_tasks={'enabled': True, 'dir': 'doc-tasks'})
        st = dict(story(), story='K-1', branch='story/K-1-points')
        self.assertEqual(run(cfg=cfg, story=st, unreviewed=[(T1, ['doc-tasks/README.md'])])[0], 'ARM')
        self.assertEqual(run(cfg=cfg, story=st, unreviewed=[(T2, ['src/b.js']), (T1, ['doc-tasks/README.md', 'src/a.js'])]),
                         ('HOLD', f'unreviewed_changes:src/a.js,src/b.js:since={T1}'))

    def test_auto_merge_switched_off_by_a_person_stays_off(self):
        for name in ('armed', 'auto_merge_off'):
            self.assertEqual(run(story=dict(story(), **{name: {'head': HEAD}})), ('HOLD', 'auto_merge_turned_off'))
            self.assertEqual(run(story=dict(story(), **{name: {'head': T1}}))[0], 'ARM')       # an older head
        armed = pr(auto_merge={'merge_method': 'squash'}, mergeable_state='blocked')
        self.assertEqual(run(pr=armed, story=dict(story(), armed={'head': HEAD})), ('WAIT', 'already_armed'))

    def test_a_reviewed_commit_that_is_not_in_the_pull_request_holds(self):
        self.assertEqual(run(commits=COMMITS[1:]), ('HOLD', 'task_commit_not_in_pr:K-2'))

    def test_the_kits_own_checks_are_required_even_when_protection_forgets_them(self):
        branch = {'protection': {'required_status_checks': {'contexts': ['test']}}}
        self.assertEqual(run(branch=branch, check_runs=RUNS[:1])[0], 'WAIT')

    def test_links_and_stops_hold(self):
        self.assertEqual(run(link_holds=['board:NEW:K-9']), ('HOLD', 'board:NEW:K-9'))
        self.assertEqual(run(story=dict(story(), blocked={'reason': 'DEPENDENCY'})),
                         ('HOLD', 'story_blocked:DEPENDENCY'))

    def test_an_unknown_state_holds_and_is_named(self):
        self.assertEqual(run(story=dict(story(), state='weird')),
                         ('HOLD', 'unknown_state:weird:allowed=tasks,pr,merged,abandoned'))

    def test_an_unknown_status_holds_also_on_a_persons_task_for_after_the_merge(self):
        human = {'key': 'K-9', 'status': 'doing', 'owner': 'human', 'after_merge': True}
        self.assertEqual(run(story=story(tasks=story()['tasks'] + [human])),
                         ('HOLD', 'unknown_status:K-9:doing:allowed=todo,implementing,review,filter,fixing,done'))

    def test_an_older_record_without_a_state_still_arms(self):
        self.assertNotIn('state', story())
        self.assertEqual(run(story=story())[0], 'ARM')


POLICY = 'devloop/merge-policy'


class HumanApprovalTest(unittest.TestCase):
    """Only the two exceptions wait for a person, and only for a listed one, on this commit."""

    def setUp(self):
        self.cfg = dict(CFG, checks=dict(CFG['checks'], policy=POLICY), limits={'max_changed_lines': 1500},
                        merge_policy={'manual_approval_label': 'human-approval', 'approvers': ['Lead', 'second']})
        self.branch = {'protection': {'required_status_checks': {
            'contexts': BRANCH['protection']['required_status_checks']['contexts'] + [POLICY]}}}
        self.big = pr(additions=1500, deletions=1)

    def gate(self, **kw):
        return run(**dict(dict(cfg=self.cfg, branch=self.branch), **kw))

    def review(self, login='Lead', state='APPROVED', head=HEAD, at='2026-12-13T11:00:00Z', body='', n=50):
        return {'id': n, 'user': {'login': login}, 'state': state, 'commit_id': head, 'submitted_at': at, 'body': body}

    def test_the_limit_itself_needs_nobody(self):
        self.assertEqual(self.gate(pr=pr(additions=1499, deletions=1)), ('ARM', f'{HEAD} lines=1500'))
        self.assertEqual(self.gate(pr=self.big), ('WAIT_HUMAN_APPROVAL', f'{HEAD} size:lines=1501,cap=1500'))

    def test_a_listed_persons_approval_of_this_head_releases_it(self):
        for text in ('', 'looks good to me'):      # an approval with a text is not feedback
            self.assertEqual(self.gate(pr=self.big, reviews=APPROVED + [self.review(body=text)])[0], 'ARM')

    def test_who_and_what_does_not_count(self):
        for rv in (self.review('someone'), self.review(head=T1), self.review('owner'),
                   self.review(state='COMMENTED', at='2026-12-13T09:00:00Z')):
            self.assertEqual(self.gate(pr=self.big, reviews=APPROVED + [rv])[0], 'WAIT_HUMAN_APPROVAL', rv)

    def test_withdrawn_dismissed_or_replaced_approval_waits_or_holds(self):
        first = self.review()
        gone = dict(first, state='DISMISSED')
        self.assertEqual(self.gate(pr=self.big, reviews=APPROVED + [gone])[0], 'WAIT_HUMAN_APPROVAL')
        no = self.review(state='CHANGES_REQUESTED', at='2026-12-13T11:05:00Z', n=51)
        self.assertEqual(self.gate(pr=self.big, reviews=APPROVED + [first, no]), ('HOLD', 'changes_requested:review:51'))
        again = self.review(at='2026-12-13T11:10:00Z', n=52)
        self.assertEqual(self.gate(pr=self.big, reviews=APPROVED + [first, no, again])[0], 'ARM')

    def test_an_approvers_change_request_survives_a_new_commit(self):
        no = self.review(state='CHANGES_REQUESTED', head=T1)
        self.assertEqual(self.gate(reviews=APPROVED + [no]), ('HOLD', 'changes_requested:review:50'))

    def test_approval_lifts_only_the_exception(self):
        runs = [dict(RUNS[0], conclusion='failure')] + RUNS[1:]
        self.assertEqual(self.gate(pr=self.big, reviews=APPROVED + [self.review()], check_runs=runs),
                         ('HOLD', 'check_failed:test'))

    def label(self, login, event='labeled'):
        return {'event': event, 'label': {'name': 'human-approval'}, 'actor': {'login': login}}

    def test_only_an_approver_can_set_or_lift_the_label(self):
        wait = 'WAIT_HUMAN_APPROVAL'
        self.assertEqual(self.gate(label_events=[self.label('lead')]), (wait, f'{HEAD} label'))
        self.assertEqual(self.gate(label_events=[self.label('owner')])[0], 'ARM')
        self.assertEqual(self.gate(label_events=[self.label('lead'), self.label('owner', 'unlabeled')])[0], wait)
        self.assertEqual(self.gate(label_events=[self.label('lead'), self.label('second', 'unlabeled')])[0], 'ARM')

    def test_without_the_policy_check_in_protection_an_exception_is_never_armed(self):
        self.assertEqual(self.gate(pr=self.big, reviews=APPROVED + [self.review()], branch=BRANCH),
                         ('HOLD', f'policy_check_not_required:{POLICY}'))
        self.assertEqual(self.gate(branch=BRANCH)[0], 'ARM')      # an ordinary pull request does not need it

    def test_the_gate_does_not_wait_for_the_check_it_sets(self):
        self.assertEqual(self.gate()[0], 'ARM')

    def test_a_running_check_never_hides_a_missing_approval_of_an_armed_pull_request(self):
        runs = [dict(RUNS[0], status='in_progress', conclusion=None)] + RUNS[1:]
        on = {'auto_merge': {'merge_method': 'squash'}, 'mergeable_state': 'blocked'}
        label = [self.label('lead')]
        self.assertEqual(self.gate(check_runs=runs, label_events=label)[0], 'WAIT')
        self.assertEqual(self.gate(pr=pr(**on), check_runs=runs, label_events=label), ('WAIT_HUMAN_APPROVAL', f'{HEAD} label'))
        self.assertEqual(self.gate(pr=pr(mergeable=None, **on), label_events=label)[0], 'WAIT_HUMAN_APPROVAL')
        gone = dict(self.review(), state='DISMISSED')
        self.assertEqual(self.gate(pr=pr(additions=5000, **on), reviews=APPROVED + [gone], check_runs=runs)[0],
                         'WAIT_HUMAN_APPROVAL')
        nobody = dict(self.cfg, merge_policy={'approvers': []})
        self.assertEqual(run(cfg=nobody, branch=self.branch, pr=pr(additions=5000, **on), check_runs=runs)[0], 'ESCALATE_SIZE')

    def test_comments_by_an_approver_are_read_first(self):
        said = self.review(state='COMMENTED', body='why this way?')
        self.assertEqual(self.gate(reviews=APPROVED + [said]), ('HOLD', 'human_feedback:review:50'))
        self.assertEqual(self.gate(reviews=APPROVED + [said], story=dict(story(), acked_comments=['50']))[0], 'ARM')


class BoardHoldTest(StoryCase):
    """The board as the stand-in shows it at that moment, against a record that commands/story.py wrote."""

    def setUp(self):
        super().setUp()
        self.to_pull_request()
        self.to_gate()
        self.server.writes.clear()

    def holds(self):
        """The gate writes nothing, on the board and in the record, whatever it finds."""
        before = self.record()
        found = board_differences(self.cfg, before)
        self.assertEqual((self.server.writes, self.record()), ([], before))
        return found

    def test_a_board_that_agrees_holds_nothing(self):
        self.server.seen.clear()
        self.assertEqual(self.holds(), [])
        self.assertIn('/tasks/by-number/456', [path for path, _ in self.server.seen])
        self.assertEqual([path for path, _ in self.server.seen if 'activities' in path], [])   # no comment is read
        self.move(S, 'Todo')
        with mock.patch('commands.gate.facts.board_on', return_value=False):
            self.assertEqual(self.holds(), [])

    def test_a_subtask_that_is_not_in_the_record_holds(self):
        self.add('APPAI-458', 'Bug')                              # after the last sync
        self.assertEqual(self.holds(), ['board:NEW:APPAI-458'])
        write_auto_merge(self.cfg, S, sha(20))
        self.assertEqual(self.holds(), ['board:LATE:APPAI-458'])

    def test_a_subtask_of_the_team_has_to_be_done_and_there(self):
        self.move('APPAI-457', 'Review')
        self.assertEqual(self.holds(), ['board:NOT_DONE_ON_BOARD:APPAI-457'])
        self.take_out('APPAI-457')
        self.assertEqual(self.holds(), ['board:NOT_A_SUBTASK:APPAI-457'])

    def test_a_persons_subtask_holds_unless_it_is_for_after_the_merge(self):
        for mark in ((), ('--after-merge',)):
            with self.subTest(mark):
                self.setUp()
                self.st('add-task', '--task', 'APPAI-459', '--summary', 'Buy it', '--owner', 'human', *mark)
                self.add('APPAI-459', who=[DANA])
                self.st('sync')
                waits = 'human_task_open:APPAI-459' in run(story=self.record(), link_holds=self.holds())[1]
                self.assertEqual((waits, self.holds()), (not mark, []))
                self.move('APPAI-459', 'Done')
                self.assertEqual(self.holds(), [] if mark else ['board:CHANGED:APPAI-459'])
                if not mark:
                    self.st('sync')
                    self.assertNotIn('APPAI-459', run(story=self.record(), link_holds=self.holds())[1])
                    self.move('APPAI-459', 'Todo')                # and it is open again
                    self.assertEqual(self.holds(), ['board:CHANGED:APPAI-459'])
        self.move('APPAI-459', 'Todo')
        self.give('APPAI-459')                                    # the team's now, and never built
        self.assertEqual(self.holds(), ['board:CHANGED:APPAI-459'])

    def test_the_commits_of_a_subtask_that_a_person_took_are_named_until_they_are_reviewed(self):
        def ranges():
            tasks, commits = self.record()['tasks'], [{'sha': sha(n)} for n in range(10, 24)]
            return [found for found in unreviewed_ranges(compare, 'main', tasks, commits, sha(23)) if found[1]]

        def compare(a, b):
            first, last = 9 if a == 'main' else int(a, 16), int(b, 16)
            return [f'f{n}' for n in range(first + 1, last + 1)], sha(first)

        self.add('APPAI-458', 'Bug')
        self.st('sync')
        self.st('task', '--task', 'APPAI-458', '--status', 'implementing', '--lane', 'normal')
        self.give('APPAI-458', DANA)
        self.st('task', '--task', 'APPAI-458', '--status', 'review', '--base', sha(20), '--head', sha(22), code=11)
        self.st('resume', '--note', 'n', '--keep', 'APPAI-458', 'chat')
        self.st('sync')
        self.assertIn('human_task_open:APPAI-458', run(story=self.record())[1])
        self.assertIn('REFUSED not done yet: APPAI-458', self.st('verify', '--head', sha(22), code=1))
        self.move('APPAI-458', 'Done')
        self.st('sync')
        unreviewed = [(sha(10), [f'f{n}' for n in range(11, 24)])]
        self.assertEqual(ranges(), unreviewed)
        self.assertIn(f':since={sha(10)}', run(story=self.record(), unreviewed=ranges())[1])
        self.add('APPAI-459', 'Bug')                              # the way on: their review, from `since`
        self.st('sync')
        self.st('task', '--task', 'APPAI-459', '--status', 'implementing', '--lane', 'normal')
        self.st('task', '--task', 'APPAI-459', '--status', 'review', '--base', sha(10), '--head', sha(23))
        for stage, then in (('review', 'filter'), ('filter', 'done')):
            self.st('review', '--task', 'APPAI-459', '--stage', stage, '--verdict', 'PASS', '--head', sha(23),
                    '--report', 'r')
            self.assertEqual(ranges(), unreviewed)
            self.st('task', '--task', 'APPAI-459', '--status', then)
        self.assertEqual(ranges(), [])

    def test_a_story_that_is_not_as_the_record_has_it_holds(self):
        for what, act in (('STATUS_BEHIND', lambda: self.move(S, 'In Progress')),
                          ('STATUS_CONFLICT', lambda: self.move(S, 'Done')),
                          ('REFINEMENT', lambda: self.move(S, 'Refinement')),
                          ('TAKEN_OVER', lambda: self.give(S, DANA)),
                          ('DELETED', lambda: self.server.tasks.remove(self.item(S)))):
            with self.subTest(what):
                self.setUp()
                act()
                self.assertEqual(self.holds(), [f'board:{what}:{S}'])

    def gate(self, *flags, on=False, down=False, refused=None, not_started=None, answers=None, **pull):
        """The whole command, with GitHub's answers left empty but for the pull request and `answers`, {path: answer}.
        For the command `not_started` gh is not there. Returns (what it printed, the exit code, the calls of gh)."""
        def gh_pr(*args, **_):  # no command changes the record between the decision and what is recorded of it
            for locked in (records_locked, auto_merge_locked):
                with self.assertRaises(RecordInUse), locked(self.cfg, 0):
                    pass
            self.assertEqual(args[3], '7')                        # the pull request of the record
            if args[2] == not_started:
                raise FileNotFoundError(2, 'No such file or directory', 'gh')
            if args[2] == 'view':
                return json.dumps({'autoMergeRequest': pull['auto_merge'], 'headRefOid': pull['head']['sha'],
                                   'state': pull['state'].upper()})
            return sys.exit(refused) if refused else ''
        pull, app = pr(head={'sha': sha(20)}, auto_merge={'merge_method': 'squash'} if on else None, **pull), \
            mock.Mock(side_effect=ConnectionError if down else None)
        app.return_value.bot_login = BOT
        app.return_value.get.side_effect = lambda path, **_: pull if path == 'pulls/7' else \
            (answers or {}).get(path, {} if path.startswith(('commits/', 'branches/')) else [])
        gh = mock.Mock(side_effect=gh_pr)
        with mock.patch('commands.merge_gate.load', return_value=self.cfg), \
                mock.patch('commands.merge_gate.check_settings', return_value=([], [])), \
                mock.patch('commands.gate.facts.unreviewed_ranges', return_value=[]), \
                mock.patch('commands.merge_gate.LOCK_SECONDS', 0.2), mock.patch('shared.github.api.GitHubApp', app), \
                mock.patch('commands.gate.turn_off_without_records_lock.LOCK_SECONDS', 0.2), \
                mock.patch('commands.gate.turn_off_without_records_lock.gh_pr', gh), \
                mock.patch('shared.github.approvals.review_facts', return_value=('APPROVED', True)), \
                mock.patch('commands.gate.auto_merge.gh_pr', gh), \
                mock.patch.object(sys, 'argv', ['devloop merge_gate', '--story', S, *flags]), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out), \
                self.assertRaises(SystemExit) as end:
            main()
        return out.getvalue(), end.exception.code, [call.args[-1] for call in gh.call_args_list]

    def test_a_board_that_cannot_be_read_holds_and_turns_auto_merge_off(self):
        self.assertNotIn('board:', self.gate()[0])
        write_auto_merge(self.cfg, S, sha(20))
        self.server.instead = (503, b'down')
        out, code, calls = self.gate('--arm', on=True)
        self.assertIn('board:NOT_READ:503', out)
        self.assertEqual((code, calls), (5, ['--disable-auto']))
        self.assertNotIn('armed', self.record())                  # written under the gate's own lock

    def test_a_record_in_use_holds_after_a_short_wait(self):
        write_auto_merge(self.cfg, S, sha(20))
        before, clock = self.record(), [0]

        def sleep(seconds):                                       # a loaded machine
            clock[0] += 3 * seconds
        with records_locked(self.cfg), mock.patch('time.monotonic', lambda: clock[0]):
            for flags in ((), ('--arm',), ('--rearm',)):
                with self.subTest(flags), mock.patch('time.sleep', side_effect=sleep) as slept:
                    out, code, calls = self.gate(*flags, on=True, down=True)      # GitHub is not even asked
                    self.assertEqual(slept.call_count, 1)         # 0.2 seconds are over after 0.3
                    self.assertEqual((out.splitlines()[0], code, calls), ('HOLD record_in_use', 5, []))
                    self.assertIn('auto-merge is as it was: run this command again', out)
                    self.assertEqual(self.record(), before)
        self.assertEqual(self.gate('--disarm', on=True)[1:], (0, ['--disable-auto']))
        self.assertEqual(self.record()['history'][-1]['event'], 'disarmed')       # by the gate, not by a person
        self.assertNotIn('auto_merge_off', self.record())

    def holds_and_does_nothing(self, flag, why, calls=(), **github):
        """Without the lock on the records. `why` is what the gate says then."""
        kept = read_kept_turn_off(self.cfg, S)
        with records_locked(self.cfg):
            out, code, called = self.gate(flag, on=True, **github)
        self.assertEqual((out.splitlines()[0], code, called), ('HOLD record_in_use', 5, list(calls)))
        self.assertIn(why, out.splitlines()[1])
        self.assertIn('nothing was done, auto-merge is as it was', out)
        self.assertEqual(read_kept_turn_off(self.cfg, S), kept)

    def test_disarm_does_not_need_the_record(self):
        def keep(*args):                                          # an arming waits until it is kept
            with self.assertRaises(RecordInUse), auto_merge_locked(self.cfg, 0):
                pass
            keep_turn_off(*args)
        write_auto_merge(self.cfg, S, sha(20))
        before = self.record()
        with records_locked(self.cfg), \
                mock.patch('commands.gate.turn_off_without_records_lock.keep_turn_off', side_effect=keep), \
                mock.patch('shared.story.kept_turn_off.now', return_value='2026-12-29T00:00:00Z'):
            self.assertEqual(self.gate('--disarm', on=True, down=True),        # the GitHub App is not asked
                             ('DISARMED pr=7 while the record was in use: --disarm\n', 0, [LOOK, '--disable-auto']))
        self.assertEqual(self.record(), before)
        self.assertEqual(read_kept_turn_off(self.cfg, S),
                         {'head': sha(20), 'at': '2026-12-29T00:00:00Z', 'why': 'record_in_use --disarm'})

    def test_the_guard_does_not_need_the_record_of_a_story_that_is_stopped_or_has_ended(self):
        def end():
            self.give(S, DANA)
            self.st('sync', code=12)
        for why, act in (('story_blocked:DEPENDENCY',
                          lambda: self.st('block', '--reason', 'DEPENDENCY', '--note', 'n')), ('story_closed', end)):
            with self.subTest(why):
                self.setUp()
                write_auto_merge(self.cfg, S, sha(20))
                act()
                before = self.record()
                with records_locked(self.cfg):
                    self.assertEqual(self.gate('--guard', on=True, down=True), (
                        f'DISARMED pr=7 while the record was in use: {why}\n', 0, [LOOK, '--disable-auto']))
                self.assertEqual((self.record(), read_kept_turn_off(self.cfg, S)['why']),
                                 (before, f'record_in_use {why}'))

    def test_the_guard_needs_the_record_of_a_story_that_goes_on(self):
        write_auto_merge(self.cfg, S, sha(20))
        self.give(S, DANA)                                        # with the record it would turn auto-merge off
        self.holds_and_does_nothing('--guard', f'{S} is neither stopped nor ended')

    def test_the_guard_reads_the_record_when_no_other_gate_can_arm_any_more(self):
        write_auto_merge(self.cfg, S, sha(20))
        goes_on = self.record()
        self.st('block', '--reason', 'DEPENDENCY', '--note', 'n')

        def meanwhile_it_goes_on(*args):
            write_record(self.cfg, goes_on)
            return auto_merge_locked(*args)
        with mock.patch('commands.gate.turn_off_without_records_lock.auto_merge_locked',
                        side_effect=meanwhile_it_goes_on):
            self.holds_and_does_nothing('--guard', 'is neither stopped nor ended')

    def test_without_the_record_the_gate_says_why_nothing_was_done(self):
        write_auto_merge(self.cfg, S, sha(20))
        record = self.record()
        self.holds_and_does_nothing('--disarm', f'{AUTO_MERGE_IS_NOT_ON}: pr=7 state=CLOSED', [LOOK], state='closed')
        self.holds_and_does_nothing('--disarm', 'FAILED disarm', [LOOK, '--disable-auto'], refused='FAILED disarm')
        self.holds_and_does_nothing('--disarm', "No such file or directory: 'gh'", [LOOK], not_started='view')
        self.holds_and_does_nothing('--disarm', "No such file or directory: 'gh'", [LOOK, '--disable-auto'],
                                    not_started='merge')
        with auto_merge_locked(self.cfg):
            self.holds_and_does_nothing('--disarm', 'another merge gate is at work')
        write_record(self.cfg, dict(record, pr=None))
        self.holds_and_does_nothing('--disarm', f'{S} has no pull request')
        Path(record_path(self.cfg, S)).write_text('{')
        self.holds_and_does_nothing('--disarm', 'state_corrupt:')
        os.remove(record_path(self.cfg, S))
        self.holds_and_does_nothing('--disarm', f'NO_STORY {S}')
        os.mkdir(record_path(self.cfg, S))                        # it is there, and to open it is an OSError
        self.holds_and_does_nothing('--disarm', 'Is a directory')

    def test_a_turn_off_that_cannot_be_kept_does_not_count_as_nothing(self):
        write_auto_merge(self.cfg, S, sha(20))
        with mock.patch('commands.gate.turn_off_without_records_lock.gh_pr', return_value=AUTO_MERGE_ON), \
                mock.patch('commands.gate.turn_off_without_records_lock.keep_turn_off', side_effect=OSError), \
                self.assertRaises(OSError):
            turn_off_without_records_lock(self.cfg, S, False, time.monotonic() + TURN_OFF_WITHOUT_RECORDS_SECONDS)

    def test_of_two_gates_without_the_record_the_second_does_nothing(self):
        write_auto_merge(self.cfg, S, sha(20))
        with records_locked(self.cfg):
            self.assertEqual(self.gate('--disarm', on=True)[1], 0)
            kept = read_kept_turn_off(self.cfg, S)
            out, code, calls = self.gate('--disarm')
        self.assertEqual((out.splitlines()[:2], code, calls),
                         (['HOLD record_in_use', f'{AUTO_MERGE_IS_NOT_ON}: pr=7 state=OPEN'], 5, [LOOK]))
        self.assertEqual(read_kept_turn_off(self.cfg, S), kept)

    def test_a_turn_off_after_a_new_commit_is_taken_over_too(self):
        write_auto_merge(self.cfg, S, sha(19))
        with records_locked(self.cfg):
            self.gate('--disarm', on=True)                        # the pull request is on sha(20) by now
        self.st('ack', '--note', 'n')
        self.assertEqual((self.record()['turned_off']['head'], 'armed' in self.record()), (sha(19), False))

    def test_the_whole_run_without_the_record_has_one_deadline(self):
        """On a loaded machine the wait for the records ends late. After that each step uses all it may."""
        clock, limits, first_wait = [1000], [], LOCK_SECONDS + 22

        def sleep(_):
            clock[0] += first_wait

        def lock(cfg, wait_seconds):
            clock[0] += wait_seconds
            return contextlib.nullcontext()

        def gh(command, timeout, **_):
            limits.append(timeout)
            clock[0] += timeout
            return subprocess.CompletedProcess(command, 0, AUTO_MERGE_ON, '')
        with records_locked(self.cfg), mock.patch('time.monotonic', lambda: clock[0]), \
                mock.patch('time.sleep', side_effect=sleep), mock.patch('subprocess.run', side_effect=gh), \
                mock.patch('commands.gate.turn_off_without_records_lock.auto_merge_locked', side_effect=lock), \
                mock.patch('commands.merge_gate.load', return_value=self.cfg), \
                mock.patch.object(sys, 'argv', ['devloop merge_gate', '--story', S, '--disarm']), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as end:
            main()
        self.assertEqual(end.exception.code, 0)
        look = TURN_OFF_WITHOUT_RECORDS_SECONDS - first_wait - LOCK_SECONDS - TURN_OFF_SECONDS
        self.assertEqual((limits, clock), ([look, TURN_OFF_SECONDS], [1000 + TURN_OFF_WITHOUT_RECORDS_SECONDS]))

    def test_the_second_wait_does_not_use_the_time_that_is_kept_for_the_turn_off(self):
        """The first one ends late, with less than LOCK_SECONDS left before that time."""
        clock, kept_from = [1000], 1000 + TURN_OFF_WITHOUT_RECORDS_SECONDS - TURN_OFF_SECONDS

        def sleep(_):
            clock[0] = max(clock[0] + 1, kept_from - LOCK_SECONDS / 2)
        with records_locked(self.cfg), auto_merge_locked(self.cfg), mock.patch('time.monotonic', lambda: clock[0]), \
                mock.patch('time.sleep', side_effect=sleep), mock.patch('subprocess.run') as gh, \
                mock.patch('commands.merge_gate.load', return_value=self.cfg), \
                mock.patch.object(sys, 'argv', ['devloop merge_gate', '--story', S, '--disarm']), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out), \
                self.assertRaises(SystemExit) as end:
            main()
        self.assertEqual((out.getvalue().splitlines()[:2], end.exception.code),
                         (['HOLD record_in_use', 'another merge gate is at work'], 5))
        gh.assert_not_called()
        self.assertEqual(clock[0], kept_from)

    def test_a_command_whose_paca_does_not_answer_keeps_auto_merge_on_no_longer(self):
        write_auto_merge(self.cfg, S, sha(20))
        asked, answers = threading.Event(), threading.Event()
        self.addCleanup(answers.set)

        def meanwhile():
            self.server.meanwhile = lambda: None
            asked.set()
            answers.wait(10)
        self.server.meanwhile = meanwhile
        command = threading.Thread(target=self.st, args=('block', '--reason', 'HUMAN_APPROVAL', '--note', 'n'))
        command.start()
        self.assertTrue(asked.wait(10))
        self.assertEqual(self.gate('--guard', on=True)[1:], (5, []))           # this stop does not hold the gate
        self.assertEqual(self.gate('--disarm', on=True)[1:], (0, [LOOK, '--disable-auto']))
        answers.set()
        command.join()
        self.assertEqual((self.record()['blocked']['reason'], 'armed' in self.record()), ('HUMAN_APPROVAL', True))
        out, code, calls = self.gate('--arm', answers=self.every_condition_met())
        self.assertTrue(out.startswith(f'ARM {sha(20)} '), out)
        self.assertEqual((code, calls), (0, [sha(20), LOOK]))
        record = self.record()
        self.assertEqual([entry['event'] for entry in record['history'][-3:]], ['block', 'disarmed', 'armed'])
        self.assertEqual((record['armed']['head'], 'auto_merge_off' in record), (sha(20), False))

    def test_the_guard_turns_off_and_records_why(self):
        write_auto_merge(self.cfg, S, sha(20))
        self.give(S, DANA)
        out, code, calls = self.gate('--guard', on=True, refused='FAILED disarm pr=7: gh gave no answer')
        self.assertIn('armed', self.record())                     # still on: the next look tries again
        self.assertNotIn('turned_off', self.record())
        self.assertNotEqual(code, 0)
        out, code, calls = self.gate('--guard', on=True)
        self.assertTrue(out.startswith('HOLD ') and out.endswith('DISARMED pr=7\n'), out)
        self.assertEqual((code, calls), (0, ['--disable-auto']))
        record = self.record()
        self.assertEqual((record['turned_off']['head'], record['turned_off']['why']), (sha(20), out.splitlines()[0]))
        self.assertIn(f'board:TAKEN_OVER:{S}', record['turned_off']['why'])
        self.assertEqual((record['history'][-1]['event'], 'armed' in record, 'auto_merge_off' in record),
                         ('disarmed', False, False))              # by the gate, not by a person
        self.assertEqual(self.next(), f"GATE pr=7 head={sha(20)} turned_off={record['turned_off']['why']}")
        write_auto_merge(self.cfg, S, sha(20))
        self.assertNotIn('turned_off', self.record())

    def test_the_guard_ends_what_an_ended_story_left_on(self):
        for how, act in (('taken_over', lambda: self.give(S, DANA)),
                         ('deleted', lambda: self.server.tasks.remove(self.item(S)))):
            for pull, why, calls in (({}, 'DENY story_closed', ['--disable-auto']),
                                     ({'state': 'closed', 'merged': True}, 'DENY state=closed merged', [])):
                with self.subTest(how, why=why):
                    self.setUp()
                    write_auto_merge(self.cfg, S, sha(20))
                    self.assertEqual(self.gate('--guard', state='closed', merged=True)[1:], (0, []))
                    self.assertIn('armed', self.record())         # a Story that goes on: `devloop story merged` is next
                    act()
                    self.st('sync', code=12)
                    self.assertEqual((self.record()['ended']['how'], 'armed' in self.record()), (how, True))
                    self.assertEqual(self.gate('--guard', on=True, **pull)[1:], (0, calls))
                    self.assertEqual((self.record()['turned_off']['why'], 'armed' in self.record()), (why, False))

    def test_auto_merge_goes_off_when_a_person_stops_the_story_on_the_board(self):
        for known, why in ((False, f'board:REFINEMENT:{S}'), (True, 'story_blocked:REFINEMENT')):
            with self.subTest(known=known):
                self.setUp()
                write_auto_merge(self.cfg, S, sha(20))
                self.move(S, 'Refinement')
                if known:
                    self.assertIn('DISARM', self.st('sync', code=11))
                out, _, calls = self.gate('--guard', on=True)
                self.assertIn(why, out)
                self.assertEqual((calls, 'armed' in self.record()), (['--disable-auto'], False))
                self.assertIn(why, self.gate('--arm')[0])

    def every_condition_met(self):
        """GitHub's answers with which the gate says ARM."""
        self.cfg['doc_tasks'] = {'enabled': False}
        checks = self.cfg['checks']

        def passed(*names):
            return {'statuses': [{'context': checks[name], 'state': 'success'} for name in names]}
        return {'pulls/7/commits': [{'sha': sha(10)}, {'sha': sha(20)}],
                'pulls/7/reviews': [dict(APPROVED[0], commit_id=sha(20))],
                f'commits/{sha(10)}/status': passed('task_review', 'task_filter'),
                f'commits/{sha(20)}/status': passed('ci', 'codex', 'final')}

    def test_a_kept_turn_off_is_not_a_persons(self):
        for flag in ('--arm', '--rearm', '--guard', '--disarm'):
            for kept in (True, False):
                with self.subTest(flag, kept=kept):
                    self.setUp()
                    write_auto_merge(self.cfg, S, sha(20))
                    if kept:
                        keep_turn_off(self.cfg, S, sha(20), 'HOLD check_failed:test')
                    turn_off = read_kept_turn_off(self.cfg, S)
                    out, _, calls = self.gate(flag)
                    record = self.record()
                    self.assertEqual((calls, 'armed' in record), ([], False))
                    self.assertEqual((record.get('turned_off'), record['history'][-1]['event']),
                                     (turn_off, 'disarmed' if kept else 'switched-off'))
                    self.assertEqual('auto_merge_off' in record, not kept)
                    self.assertEqual('auto_merge_turned_off' in out, not kept and flag != '--disarm')
                    self.assertIsNone(read_kept_turn_off(self.cfg, S))

    def test_arming_takes_a_kept_turn_off_over_first(self):
        write_auto_merge(self.cfg, S, sha(20))
        keep_turn_off(self.cfg, S, sha(20), 'HOLD check_failed:test')
        out, code, calls = self.gate('--arm', answers=self.every_condition_met())
        self.assertTrue(out.startswith(f'ARM {sha(20)} '), out)
        self.assertEqual((code, calls[0]), (0, sha(20)))
        record = self.record()
        self.assertEqual([entry['event'] for entry in record['history'][-3:]], ['armed', 'disarmed', 'armed'])
        self.assertEqual((record['armed']['head'], 'turned_off' in record), (sha(20), False))
        self.assertIsNone(read_kept_turn_off(self.cfg, S))
        self.assertIn('WAIT already_armed', self.gate('--arm', on=True, mergeable_state='blocked',
                                                      answers=self.every_condition_met())[0])
        self.assertEqual(self.record()['armed'], record['armed'])       # nothing is left that would take it back

    def test_a_look_leaves_a_kept_turn_off_and_decides_as_if_it_were_taken_over(self):
        write_auto_merge(self.cfg, S, sha(20))
        answers = self.every_condition_met()
        self.assertEqual(self.gate(answers=answers)[0], 'HOLD auto_merge_turned_off\n')
        keep_turn_off(self.cfg, S, sha(20), 'HOLD check_failed:test')
        before = self.record(), read_kept_turn_off(self.cfg, S)
        with auto_merge_locked(self.cfg):                         # and it holds up nobody who turns auto-merge off
            self.assertEqual(self.gate(answers=answers), (f'ARM {sha(20)} lines=35\n', 0, []))
        self.assertEqual((self.record(), read_kept_turn_off(self.cfg, S)), before)

    def test_who_changes_auto_merge_keeps_the_gate_from_arming_and_taking_over(self):
        def after_the_records(*args):
            with self.assertRaises(RecordInUse), records_locked(self.cfg, 0):
                pass
            return auto_merge_locked(*args)
        write_auto_merge(self.cfg, S, sha(20))
        keep_turn_off(self.cfg, S, sha(20), 'HOLD check_failed:test')
        before, answers = (self.record(), read_kept_turn_off(self.cfg, S)), self.every_condition_met()
        held = auto_merge_locked(self.cfg)
        held.__enter__()
        for flag in ('--arm', '--rearm', '--guard', '--disarm'):
            with mock.patch('commands.merge_gate.auto_merge_locked', side_effect=after_the_records):
                out, code, calls = self.gate(flag, answers=answers)
            self.assertEqual((out.splitlines()[0], code, calls), ('HOLD record_in_use', 5, []))
            self.assertEqual((self.record(), read_kept_turn_off(self.cfg, S)), before)
        with mock.patch('time.sleep', side_effect=lambda _: held.__exit__(None, None, None)):     # it lets go in time
            self.assertEqual(self.gate('--arm', answers=answers)[2][0], sha(20))
        self.assertEqual(self.record()['history'][-1]['event'], 'armed')
        self.assertIsNone(read_kept_turn_off(self.cfg, S))

    def test_who_ends_in_time_is_waited_for(self):
        held = records_locked(self.cfg)
        held.__enter__()
        with mock.patch('time.sleep', side_effect=lambda _: held.__exit__(None, None, None)):
            self.assertNotIn('record_in_use', self.gate()[0])
        with records_locked(self.cfg):                  # commands/story.py has no limit
            other = threading.Thread(target=self.st, args=('ack', '--note', 'n'))
            other.start()
            other.join(0.5)
            self.assertTrue(other.is_alive())
        other.join()
        self.assertEqual(self.record()['history'][-1]['event'], 'ack')

    def test_gh_that_gives_no_answer_does_not_keep_the_record(self):
        with mock.patch('subprocess.run', side_effect=subprocess.TimeoutExpired('gh', 60)) as gh, \
                self.assertRaises(SystemExit) as end:
            gh_pr({'repo': 'o/r'}, 'arm pr=7', 'merge')
        self.assertEqual(end.exception.code, 'FAILED arm pr=7: gh gave no answer')
        self.assertEqual(gh.call_args.kwargs['timeout'], 60)


class UnreviewedRangeTest(unittest.TestCase):
    """A line of commits c1..c9 on top of main; commit n changes file f<n>."""

    def ranges(self, *tasks, head=9, first=1):
        commits = [{'sha': f'c{i}'} for i in range(first, head + 1)]

        def compare(a, b):
            place = {'main': 0, 'm0': 0, **{f'c{i}': i for i in range(1, 10)}}
            return [f'f{i}' for i in range(place[a] + 1, place[b] + 1)], ('m0' if a == 'main' else a)
        rows = [{'key': k, 'status': 'done', 'owner': 'ai', 'base': b, 'head': h} for k, b, h in tasks]
        return [(a, files) for a, files in unreviewed_ranges(compare, 'main', rows, commits, f'c{head}') if files]

    def test_reviewed_from_end_to_end(self):
        self.assertEqual(self.ranges(('A', 'm0', 'c4'), ('B', 'c4', 'c9')), [])

    def test_after_between_and_before(self):
        self.assertEqual(self.ranges(('A', 'm0', 'c4'), ('B', 'c4', 'c8')), [('c8', ['f9'])])
        self.assertEqual(self.ranges(('A', 'm0', 'c4'), ('B', 'c5', 'c9')), [('c4', ['f5'])])
        self.assertEqual(self.ranges(('A', 'c2', 'c9')), [('m0', ['f1', 'f2'])])

    def test_a_later_task_that_reaches_back_closes_the_gap(self):
        self.assertEqual(self.ranges(('A', 'm0', 'c4'), ('B', 'c5', 'c6'), ('C', 'c4', 'c9')), [])
        self.assertEqual(self.ranges(('A', 'm0', 'c4'), ('B', 'c4', 'c9'), ('C', 'c4', 'c9')), [])

    def test_without_a_reviewed_task_everything_is_unreviewed(self):
        self.assertEqual(self.ranges(head=2), [('m0', ['f1', 'f2'])])
        rows = [{'key': 'H', 'owner': 'human', 'status': 'done', 'head': None, 'base': None}]
        self.assertEqual(unreviewed_ranges(lambda a, b: (['x'], 'm0'), 'main', rows, [{'sha': 'c1'}], 'c1'), [('m0', ['x'])])

    def test_a_renamed_file_counts_under_both_names_and_an_unknown_commit_holds(self):
        from shared.github.api import GitHubError
        gh = mock.Mock()
        gh.get.return_value = {'merge_base_commit': {'sha': 'm0'},
                               'files': [{'filename': 'doc-tasks/a.js', 'previous_filename': 'src/a.js'}]}
        self.assertEqual(comparer(gh)('main', 'c1'), (['src/a.js', 'doc-tasks/a.js'], 'm0'))
        gh.get.side_effect = GitHubError(404, 'Not Found')
        self.assertEqual(len(comparer(gh)('main', 'c1')[0]), 1)
        gh.get.side_effect = GitHubError(502, 'x')
        self.assertRaises(GitHubError, comparer(gh), 'main', 'c1')


class WrongSettingTest(unittest.TestCase):
    """The whole command with the settings of a kit. GitHub and gh are stand-ins."""

    def gate(self, flag, settings, armed=True):
        """(what gh was asked to do with auto-merge, what the gate says)"""
        kit, asked, out = tempfile.mkdtemp(), [], io.StringIO()
        self.addCleanup(shutil.rmtree, kit)
        key, record = Path(kit, 'made-up.pem'), Path(kit, 'state', 'stories', 'K-1.json')
        self.record = record
        key.write_text('made up')
        shared = (ROOT / 'workplace.toml').read_text()
        for name, value in (('app_id', '1'), ('private_key_path', key)):
            shared = shared.replace(f'{name} = ""', f'{name} = "{value}"', 1)
        Path(kit, 'workplace.toml').write_text(shared)
        Path(kit, 'workplace.local.toml').write_text(settings)
        record.parent.mkdir(parents=True)
        record.write_text(json.dumps({'story': 'K-1', 'state': 'pr', 'pr': 7, 'tasks': [], 'log': [],
                                      'armed': {'head': HEAD} if armed else None}))
        pull = pr(auto_merge={'merge_method': 'squash'} if armed else None)
        with mock.patch.dict(os.environ, DEVLOOP_KIT=kit), contextlib.redirect_stdout(out), \
                mock.patch('shared.github.api.GitHubApp.get', return_value=pull), \
                mock.patch('commands.gate.auto_merge.gh_pr',
                           side_effect=lambda cfg, what, *args: asked.append(args[2])), \
                mock.patch.object(sys, 'argv', ['devloop merge_gate', '--story', 'K-1', flag]), \
                self.assertRaises(SystemExit) as stop:
            main()
        return asked, out.getvalue() + (stop.exception.code if isinstance(stop.exception.code, str) else '')

    def test_auto_merge_goes_off_and_never_on(self):
        for settings, words in (('mode = "obsevre"', 'mode must be "act" or "observe", not \'obsevre\''),
                                ('clones = "x"', 'clones must be a table'),      # load() goes on with it
                                ('github_app.bot_login = ["x"]', 'github_app.bot_login must be a text'),
                                ('limits.pr_fix_rounds = "3"', 'limits.pr_fix_rounds must be a whole number from 0')):
            for flag in ('--arm', '--rearm', '--guard'):
                self.assertEqual(self.gate(flag, settings),
                                 (['--disable-auto'], f'DENY configuration_error: {words} (workplace.local.toml)\n'
                                                      'DISARMED pr=7\n'))
                self.assertEqual(self.gate(flag, settings, armed=False)[0], [])
            self.assertEqual(self.gate('--disarm', settings), (['--disable-auto'], 'DISARMED pr=7\n'))

    def test_what_the_app_needs_is_named_and_the_record_stays_armed(self):
        for settings, words in (('repo = "zq7"', 'repo must be owner/name'),
                                ('repo = ["zq7"]', 'repo must be owner/name'),
                                ('github_app = ["zq7"]', 'github_app must be a table'),
                                ('github_app.private_key_path = ["zq7"]',
                                 'github_app.private_key_path must be the path of a file')):
            for flag in ('--arm', '--rearm', '--guard', '--disarm'):
                self.assertEqual(self.gate(flag, settings),
                                 ([], f'configuration_error: {words} (workplace.local.toml)'))
                self.assertEqual(json.loads(self.record.read_text())['armed'], {'head': HEAD})


class GateCommandTest(unittest.TestCase):
    """What the command does with a decision: the check it sets, and auto-merge on or off."""

    def go(self, decision, *flags, armed=False, contexts=(POLICY,), detail=None, state='open', **cfg):
        calls = []
        conf = dict({'repo': 'o/r', 'checks': {'policy': POLICY},
                     'state_dir': self.enterContext(tempfile.TemporaryDirectory())}, **cfg)
        pull = pr(auto_merge={'merge_method': 'squash'} if armed else None, state=state, merged=state == 'merged')
        branch = {'protection': {'required_status_checks': {'contexts': list(contexts)}}}
        app = mock.Mock()
        app.return_value.post.side_effect = lambda _, body: calls.append(body.get('conclusion', body['status'])) or {}
        with mock.patch('commands.merge_gate.load', return_value=conf), \
                mock.patch('commands.merge_gate.fetch_and_decide',
                           return_value=(decision, detail or f'{HEAD} x', pull, branch)), \
                mock.patch('commands.merge_gate.story_pull', return_value=pull), \
                mock.patch('commands.merge_gate.records_locked', lambda *a: contextlib.nullcontext()), \
                mock.patch('commands.gate.auto_merge.write_auto_merge',
                           side_effect=lambda c, s, h: calls.append(f'record {h}')), \
                mock.patch('commands.gate.auto_merge.write_auto_merge_off_by_person',
                           side_effect=lambda *a: calls.append('off')), \
                mock.patch('commands.gate.auto_merge.write_gate_wait', side_effect=lambda *a: calls.append('wait')), \
                mock.patch('shared.github.api.GitHubApp', app), \
                mock.patch('commands.gate.auto_merge.arm', side_effect=lambda c, s, n, h: calls.append(f'arm {h}')), \
                mock.patch('commands.gate.auto_merge.disarm', side_effect=lambda *a: calls.append('disarm')), \
                mock.patch.object(sys, 'argv', ['devloop merge_gate', '--story', 'K-1', *flags]), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as end:
            main()
        return calls, end.exception.code

    def test_looking_changes_nothing(self):
        self.assertEqual(self.go('ARM'), ([], 0))
        self.assertEqual(self.go('HOLD', armed=True), ([], 5))

    def test_the_policy_check_comes_before_auto_merge(self):
        self.assertEqual(self.go('ARM', '--arm'), (['success', f'arm {HEAD}'], 0))
        self.assertEqual(self.go('ARM', '--arm', contexts=()), ([f'arm {HEAD}'], 0))

    def test_a_leak_in_the_reason_ends_the_gate_and_posts_nothing(self):
        self.assertEqual(self.go('WAIT_HUMAN_APPROVAL', '--arm', detail=f'{HEAD} /home/' + 'someone/notes'),
                         ([], 'REFUSED leak_check: home_path in the summary'))

    def test_waiting_for_a_person_keeps_the_check_open_and_auto_merge_off(self):
        self.assertEqual(self.go('WAIT_HUMAN_APPROVAL', '--arm'), (['in_progress', 'off'], 8))
        self.assertEqual(self.go('WAIT_HUMAN_APPROVAL', '--arm', armed=True), (['in_progress', 'disarm'], 8))

    def test_a_condition_that_no_longer_holds_turns_auto_merge_off(self):
        self.assertEqual(self.go('HOLD', '--arm', armed=True), (['disarm'], 5))
        self.assertEqual(self.go('HOLD', '--arm'), (['off'], 5))     # the record learns who switched it off
        self.assertEqual(self.go('DENY', '--arm', armed=True, paused=True), (['disarm'], 1))
        self.assertEqual(self.go('ESCALATE_SIZE', '--arm', armed=True), (['disarm'], 6))

    def test_the_guard_only_turns_off(self):
        for decision in ('ARM', 'WAIT', 'STALLED'):
            self.assertEqual(self.go(decision, '--guard', armed=True), ([], 0))
        for decision in ('HOLD', 'WAIT_HUMAN_APPROVAL', 'ESCALATE_SIZE', 'DENY'):
            self.assertEqual(self.go(decision, '--guard', armed=True), (['disarm'], 0))

    def test_disarm_asks_nothing_first(self):
        self.assertEqual(self.go('DENY', '--disarm', armed=True), (['disarm'], 0))
        self.assertEqual(self.go('DENY', '--disarm', armed=True, mode='observe'), (['disarm'], 0))
        self.assertEqual(self.go('DENY', '--disarm'), (['off'], 0))
        self.assertEqual(self.go('DENY', '--disarm', state='closed'), (['record None'], 0))
        self.assertEqual(self.go('DENY', '--disarm', state='merged'), ([], 0))

    def test_waiting_is_noted_so_that_the_watch_wakes_the_conductor(self):
        self.assertEqual(self.go('WAIT', '--arm', detail='check_pending:test'), (['wait'], 3))
        self.assertEqual(self.go('WAIT', '--arm', armed=True, detail='already_armed'), ([f'record {HEAD}'], 3))
        self.assertEqual(self.go('WAIT', '--arm', armed=True, detail='check_pending:test'), ([f'record {HEAD}', 'wait'], 3))
        self.assertEqual(self.go('WAIT'), ([], 3))

    def test_rearm_also_turns_off_what_must_not_merge(self):
        self.assertEqual(self.go('HOLD', '--rearm', armed=True), (['disarm'], 5))
        self.assertEqual(self.go('WAIT_HUMAN_APPROVAL', '--rearm', armed=True), (['in_progress', 'disarm'], 8))

    def test_rearm_and_observe(self):
        self.assertEqual(self.go('STALLED', '--rearm', armed=True), (['disarm', f'arm {HEAD}'], 7))
        self.assertEqual(self.go('ARM', '--rearm'), ([], 0))
        self.assertEqual(self.go('ARM', '--arm', mode='observe'), (['success'], 0))


if __name__ == '__main__':
    unittest.main()
