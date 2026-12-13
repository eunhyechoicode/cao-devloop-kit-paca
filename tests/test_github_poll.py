import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'pr-watch'))
from github_poll import diff  # noqa: E402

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


if __name__ == '__main__':
    unittest.main()
