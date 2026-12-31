import unittest

from services.pr_watch.github_poll import diff

H1, H2 = 'a' * 40, 'b' * 40
REQ = ['test', 'codex/build-test', 'fable/final-review']


def snap(**over):
    base = {'number': 5, 'head': H1, 'state': 'open', 'merged': False, 'mergeable_state': 'clean',
            'auto_merge': False, 'checks': {'test': 'success'}, 'approved_on_head': False,
            'owner_items': [], 'required': REQ}
    base.update(over)
    return base


def kinds(events):
    return [e['kind'] for e in events]


class DiffTest(unittest.TestCase):
    def test_first_sight_is_quiet(self):
        self.assertEqual(diff(None, snap()), [])

    def test_merged_and_closed(self):
        self.assertEqual(kinds(diff(snap(), snap(merged=True, state='closed'))), ['merged'])
        self.assertEqual(kinds(diff(snap(), snap(state='closed'))), ['closed'])
        self.assertEqual(diff(snap(merged=True, state='closed'), snap(merged=True, state='closed')), [])

    def test_new_failure_once(self):
        prev = snap(checks={'test': 'pending'})
        cur = snap(checks={'test': 'failure'})
        self.assertEqual(kinds(diff(prev, cur)), ['check_failed'])
        self.assertEqual(diff(cur, snap(checks={'test': 'failure'})), [])

    def test_failure_on_new_head_is_new(self):
        prev = snap(checks={'test': 'failure'})
        cur = snap(head=H2, checks={'test': 'failure'})
        self.assertEqual(kinds(diff(prev, cur)), ['check_failed'])

    def test_conflict_and_owner_feedback(self):
        cur = snap(mergeable_state='dirty', owner_items=['comment:1'])
        self.assertEqual(kinds(diff(snap(), cur)), ['conflict', 'human_feedback'])

    def test_ready_for_gate_once_per_head(self):
        green = {c: 'success' for c in REQ}
        cur = snap(checks=green, approved_on_head=True)
        self.assertEqual(kinds(diff(snap(), cur)), ['ready_for_gate'])
        again = snap(checks=green, approved_on_head=True)
        self.assertEqual(diff(cur, again), [])
        self.assertEqual(kinds(diff(None, snap(checks=green, approved_on_head=True))), ['ready_for_gate'])

    def test_ready_again_on_the_same_head_wakes_again(self):
        green = {c: 'success' for c in REQ}
        first = snap(checks=green, approved_on_head=True)
        diff(None, first)
        rerun = snap(checks=dict(green, test='pending'), approved_on_head=True)
        self.assertEqual(diff(first, rerun), [])
        self.assertEqual(kinds(diff(rerun, snap(checks=green, approved_on_head=True))), ['ready_for_gate'])

    def test_a_gate_that_waits_is_woken_once_more(self):
        green = {c: 'success' for c in REQ}
        first = snap(checks=green, approved_on_head=True)
        diff(None, first)
        waits = snap(checks=green, approved_on_head=True, gate_wait='2026-12-16T10:00:00Z')
        self.assertEqual(kinds(diff(first, waits)), ['ready_for_gate'])
        self.assertEqual(diff(waits, snap(checks=green, approved_on_head=True, gate_wait='2026-12-16T10:00:00Z')), [])

    def test_a_push_to_an_armed_pull_request_wakes_the_conductor_once(self):
        armed = snap(auto_merge=True, mergeable_state='blocked')
        moved = snap(auto_merge=True, mergeable_state='blocked', head=H2)
        self.assertEqual(kinds(diff(armed, moved)), ['head_moved'])
        self.assertEqual(diff(moved, snap(auto_merge=True, mergeable_state='blocked', head=H2)), [])
        self.assertEqual(diff(snap(), snap(head=H2)), [])

    def test_auto_merge_a_person_switched_off_wakes_the_conductor(self):
        green = {c: 'success' for c in REQ}
        armed = snap(checks=green, approved_on_head=True, auto_merge=True, mergeable_state='blocked')
        diff(None, armed)
        self.assertEqual(kinds(diff(armed, snap(checks=green, approved_on_head=True))), ['ready_for_gate'])

    def test_uncounted_approval_is_reported_once_and_not_ready(self):
        green = {c: 'success' for c in REQ}
        cur = snap(checks=green, approved_on_head=True, review_decision='REVIEW_REQUIRED', auto_merge=True)
        self.assertEqual(kinds(diff(snap(), cur)), ['approval_not_counted'])
        again = snap(checks=green, approved_on_head=True, review_decision='REVIEW_REQUIRED', auto_merge=True)
        self.assertEqual(diff(cur, again), [])
        not_armed = snap(checks=green, approved_on_head=True, review_decision='REVIEW_REQUIRED')
        self.assertEqual(kinds(diff(snap(), not_armed)), ['approval_not_counted'])

    def test_not_ready_when_armed_or_unapproved(self):
        green = {c: 'success' for c in REQ}
        self.assertEqual(diff(snap(), snap(checks=green, approved_on_head=False)), [])
        self.assertEqual(diff(snap(), snap(checks=green, approved_on_head=True, auto_merge=True)), [])


    def test_armed_but_not_merging_after_one_interval_once(self):
        green = {c: 'success' for c in REQ}
        stuck = dict(checks=green, approved_on_head=True, auto_merge=True, review_decision='APPROVED')
        first = snap(**stuck)
        self.assertEqual(diff(snap(), first), [])
        second = snap(**stuck)
        self.assertEqual(kinds(diff(first, second)), ['armed_not_merging'])
        self.assertEqual(diff(second, snap(**stuck)), [])
        self.assertEqual(diff(first, snap(**dict(stuck, mergeable_state='blocked'))), [])

    def test_a_persons_approval_label_and_change_request(self):
        base = snap(approved_by=[], changes_requested=[], needs_approval=False)
        got = snap(approved_by=['lead'], changes_requested=[], needs_approval=False)
        self.assertEqual(kinds(diff(base, got)), ['human_approved'])
        self.assertEqual(diff(got, dict(got)), [])
        self.assertEqual(kinds(diff(got, dict(base))), ['human_approval_withdrawn'])
        self.assertEqual(kinds(diff(base, dict(base, needs_approval=True))), ['approval_label'])
        self.assertEqual(kinds(diff(base, dict(base, changes_requested=['review:3']))), ['human_changes_requested'])

    def test_a_new_approval_wakes_the_conductor_although_the_head_was_ready_before(self):
        green = {c: 'success' for c in REQ}
        waiting = snap(checks=green, approved_on_head=True, review_decision='REVIEW_REQUIRED', app_counts=True)
        self.assertEqual(kinds(diff(snap(), waiting)), ['ready_for_gate'])
        approved = snap(checks=green, approved_on_head=True, review_decision='APPROVED', app_counts=True)
        self.assertEqual(kinds(diff(waiting, approved)), ['review_decision_approved'])

    def test_the_line_of_an_approval_names_a_person_only_when_an_approver_approved(self):
        for approvers, app_counts, kind, text in (
                (['dana'], True, 'human_approved', 'approved by a person'),
                (['dana'], False, 'human_approved', 'approved by a person'),
                ([], True, 'review_decision_approved', "GitHub reports it as approved, and counts the App's approval"),
                ([], False, 'review_decision_approved', 'GitHub reports it as approved')):
            with self.subTest(approvers=approvers, app_counts=app_counts):
                # approved_on_head says the opposite: only app_counts is asked
                approved = snap(review_decision='APPROVED', approved_by=approvers, app_counts=app_counts,
                                approved_on_head=not app_counts)
                [event] = diff(snap(review_decision='REVIEW_REQUIRED'), approved)
                self.assertEqual((event['kind'], event['detail']), (kind, f'pr#5 head=aaaaaaaa {text}'))


if __name__ == '__main__':
    unittest.main()
