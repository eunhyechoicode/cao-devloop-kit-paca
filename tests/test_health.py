import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'pr-watch'))
import health  # noqa: E402
import watch  # noqa: E402

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
LIMITS = {'idle_no_report_seconds': 600, 'processing_stall_seconds': 900}
ROLES = {'conductor': 'c0', 'developer': 'd0', 'filter': 'r1', 'reviewer': 'x2'}


def ago(minutes):
    return (NOW - timedelta(minutes=minutes)).isoformat()


def term(status='idle', gen=1, active=60):
    return {'status': status, 'output_generation': gen, 'last_active': ago(active)}


def msg(sender, minutes, status='delivered', text='TASK K-2 story=K-1 branch=story/k-1'):
    return {'sender_id': sender, 'created_at': ago(minutes), 'status': status, 'message': text}


def evaluate(terminals=None, inbox_to=None, inbox_from=None, last_action=None, snaps=None, now=NOW):
    terms = {tid: term() for tid in ROLES.values()}
    terms.update(terminals or {})
    return health.evaluate(ROLES, terms, inbox_to or {}, inbox_from or {}, last_action, snaps or {}, now, LIMITS)


def kinds(findings):
    return sorted((f['role'], f['kind'], f['route']) for f in findings)


class HealthTest(unittest.TestCase):
    def test_all_quiet(self):
        findings, snaps = evaluate()
        self.assertEqual(findings, [])
        self.assertEqual(set(snaps), set(ROLES))

    def test_gone_is_reported_at_once(self):
        findings, _ = evaluate(terminals={'d0': None})
        self.assertEqual(kinds(findings), [('developer', 'gone', 'conductor')])

    def test_conductor_problems_go_to_the_user(self):
        findings, _ = evaluate(terminals={'c0': None})
        self.assertEqual(kinds(findings), [('conductor', 'gone', 'user')])
        findings, _ = evaluate(terminals={'c0': term('waiting_user_answer')})
        self.assertEqual(kinds(findings), [('conductor', 'waiting_user', 'user')])

    def test_waiting_user_and_error(self):
        findings, _ = evaluate(terminals={'r1': term('waiting_user_answer'), 'x2': term('error')})
        self.assertEqual(kinds(findings), [('filter', 'waiting_user', 'conductor'),
                                           ('reviewer', 'error', 'conductor')])

    def test_idle_without_report_after_ten_minutes(self):
        inbox = {'developer': [msg('c0', 12)]}
        findings, _ = evaluate(terminals={'d0': term('idle', active=11)}, inbox_to=inbox)
        self.assertEqual(kinds(findings), [('developer', 'idle_no_report', 'conductor')])
        self.assertIn('TASK K-2', findings[0]['detail'])

    def test_idle_not_yet_ten_minutes(self):
        inbox = {'developer': [msg('c0', 12)]}
        findings, _ = evaluate(terminals={'d0': term('completed', active=5)}, inbox_to=inbox)
        self.assertEqual(findings, [])

    def test_reply_clears_idle_check(self):
        inbox = {'developer': [msg('c0', 30)]}
        replies = {'developer': [msg('d0', 20, text='DONE K-2')]}
        findings, _ = evaluate(terminals={'d0': term('idle', active=20)}, inbox_to=inbox, inbox_from=replies)
        self.assertEqual(findings, [])

    def test_messages_from_others_do_not_count_as_requests(self):
        inbox = {'developer': [msg('devloop-watch', 30)]}
        findings, _ = evaluate(terminals={'d0': term('idle', active=30)}, inbox_to=inbox)
        self.assertEqual(findings, [])

    def test_processing_stall_needs_unchanged_output_for_fifteen_minutes(self):
        snaps = {'reviewer': {'gen': 5, 'status': 'processing', 'since': ago(16)}}
        findings, new = evaluate(terminals={'x2': term('processing', gen=5)}, snaps=snaps)
        self.assertEqual(kinds(findings), [('reviewer', 'processing_stall', 'conductor')])
        self.assertEqual(new['reviewer']['since'], ago(16))

    def test_processing_with_new_output_resets_the_clock(self):
        snaps = {'reviewer': {'gen': 5, 'status': 'processing', 'since': ago(30)}}
        findings, new = evaluate(terminals={'x2': term('processing', gen=6)}, snaps=snaps)
        self.assertEqual(findings, [])
        self.assertEqual(new['reviewer']['since'], NOW.isoformat())

    def test_pending_delivery_while_idle(self):
        inbox = {'filter': [msg('c0', 11, status='pending')]}
        findings, _ = evaluate(terminals={'r1': term('idle', active=40)}, inbox_to=inbox)
        self.assertEqual(kinds(findings), [('filter', 'delivery_stuck', 'conductor')])

    def test_conductor_idle_without_acting(self):
        inbox = {'conductor': [msg('d0', 15, text='DONE K-2 base=a head=b')]}
        findings, _ = evaluate(terminals={'c0': term('idle', active=14)}, inbox_to=inbox)
        self.assertEqual(kinds(findings), [('conductor', 'idle_no_action', 'user')])

    def test_conductor_that_dispatched_is_fine(self):
        inbox = {'conductor': [msg('d0', 15, text='DONE K-2')], 'filter': [msg('c0', 14, text='REVIEW K-2')]}
        findings, _ = evaluate(terminals={'c0': term('idle', active=14), 'r1': term('processing')},
                               inbox_to=inbox)
        self.assertEqual(findings, [])

    def test_conductor_ack_counts_as_action(self):
        inbox = {'conductor': [msg('devloop-watch', 15, text='DEVLOOP WATCH')]}
        findings, _ = evaluate(terminals={'c0': term('idle', active=14)}, inbox_to=inbox,
                               last_action=NOW - timedelta(minutes=13))
        self.assertEqual(findings, [])


class StoppedStoryTest(unittest.TestCase):
    """A Story that stopped is reported to the person once for each stop."""

    def stories(self, at='2026-12-18T00:06:00+00:00'):
        return {'K-1': {'blocked': {'reason': 'HUMAN_DECISION', 'note': 'One task is left: here or a new Story?',
                                    'at': at, 'step': 'tasks', 'pr': None}},
                'K-2': {'blocked': None}}

    def test_one_alert_for_each_stop(self):
        alerts = {}
        keys, new = watch.stopped_stories(self.stories(), alerts)
        self.assertEqual(keys, ['story:K-1:2026-12-18T00:06:00+00:00'])
        self.assertEqual([(k, title) for k, title, _ in new], [(keys[0], '[devloop] K-1 stopped: HUMAN_DECISION')])
        self.assertIn('One task is left: here or a new Story?', new[0][2])
        alerts[keys[0]] = {'last_sent': '2026-12-18T00:10:00+00:00'}
        self.assertEqual(watch.stopped_stories(self.stories(), alerts), (keys, []))       # hours later: nothing new
        again, new = watch.stopped_stories(self.stories(at='2026-12-18T05:00:00+00:00'), alerts)
        self.assertEqual([k for k, _, _ in new], again)                                   # it stopped a second time
        self.assertNotEqual(again, keys)

    def test_the_pull_request_is_named(self):
        stories = self.stories()
        stories['K-1']['blocked'].update(reason='HUMAN_APPROVAL', step='pr', pr=7)
        self.assertIn('Pull request #7.', watch.stopped_stories(stories, {})[1][0][2])


if __name__ == '__main__':
    unittest.main()
