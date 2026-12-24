import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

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


class ArmedStoryTest(unittest.TestCase):
    """The gate looks at every armed Story at every look, and what it did is told. The gate is a stand-in."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = {'kit': 'kit', 'state_dir': tmp.name, 'owner_login': 'owner', 'base_branch': 'main'}
        os.mkdir(os.path.join(tmp.name, 'stories'))
        self.store, self.alerts, self.counters, self.now = watch.Store(self.cfg), {}, {}, NOW
        self.asked, self.answer = [], (0, 'WAIT already_armed\n', '')
        self.write('K-1', armed={'head': 'h'})
        gate = mock.patch.object(watch.subprocess, 'run', side_effect=self.gate)
        gate.start()
        self.addCleanup(gate.stop)

    def write(self, key, state='pr', pr=7, **fields):
        with open(os.path.join(self.cfg['state_dir'], 'stories', key + '.json'), 'w') as fh:
            json.dump({'story': key, 'state': state, 'pr': pr, **fields}, fh)

    def gate(self, cmd, timeout, **_):
        self.assertEqual((cmd[1:3], timeout), ([os.path.join('kit', 'bin', 'merge_gate.py'), '--story'], 120))
        self.asked.append(cmd[3:])
        if isinstance(self.answer, Exception):
            raise self.answer
        return subprocess.CompletedProcess(cmd, *self.answer)

    def look(self, minutes=5, **flags):
        """One look, so many minutes after the last: [(wake line, title, body)] of what is told now."""
        self.now += timedelta(minutes=minutes)
        keys, new = watch.armed_stories(self.cfg, self.store, self.alerts, self.counters, self.now, 1800, **flags)
        told = {key: {'last_sent': self.now.isoformat()} for key, *_ in new}
        self.alerts = {key: told.get(key) or self.alerts[key] for key in keys}
        return [rest for _, *rest in new]

    def test_every_armed_story_is_looked_at_also_one_that_ended(self):
        self.write('K-2', state='abandoned', armed={'head': 'h'})
        self.write('K-3')
        self.write('K-4', armed={'head': 'h'}, merged={'head': 'h'})
        self.assertEqual((self.look(), self.look()), ([], []))
        self.assertEqual(self.asked, [['K-1', '--guard'], ['K-2', '--guard']] * 2)

    def test_a_turn_off_is_told_once(self):
        off = {'head': 'h', 'at': '2026-12-24T10:00:00Z', 'why': 'HOLD board:TAKEN_OVER:K-1'}
        self.write('K-1', turned_off=off)
        [(line, title, body)] = self.look()
        self.assertEqual(line, '- GATE turned_off: K-1 pr#7 HOLD board:TAKEN_OVER:K-1')
        self.assertEqual(title, '[devloop] K-1: auto-merge is not on any more')
        for word in ('#7', 'K-1', '`HOLD board:TAKEN_OVER:K-1`'):
            self.assertIn(word, body)
        self.assertEqual((self.look(), self.look(60), self.asked), ([], [], []))
        self.write('K-1', state='abandoned', turned_off=dict(off, at='2026-12-24T12:00:00Z', why='DENY story_closed'),
                   ended={'how': 'taken_over', 'found': 'it is assigned to Dana'})
        self.assertIn('DENY story_closed (abandoned taken_over: it is assigned to Dana)', self.look()[0][0])

    def test_a_gate_that_could_not_look_is_told_at_once_and_again_while_it_lasts(self):
        failed = 'FAILED disarm pr=7: gh gave no answer'
        for answer, said in (((1, 'DENY story_closed\n', failed), 'DENY story_closed; ' + failed),
                             ((1, '', 'Traceback\nGitHubError: github 0: no route\n'), 'GitHubError: github 0: no route'),
                             (subprocess.TimeoutExpired('gate', 120), 'no answer in 120 seconds')):
            with self.subTest(said):
                self.answer = answer
                [(line, title, body)] = self.look()
                self.assertEqual(line, f'- GATE not_checked: K-1 pr#7 auto-merge is on: {said}')
                self.assertEqual(title, '[devloop] K-1: auto-merge is on and the gate cannot check it')
                self.assertIn(said, body)
                self.assertEqual((self.look(), len(self.look(30))), ([], 1))
                self.answer = (0, 'WAIT already_armed', '')
                self.assertEqual(self.look(), [])

    def test_a_record_in_use_is_told_when_it_lasts(self):
        busy, fine = (5, 'HOLD record_in_use\n', 'hint: run it again\n'), (0, 'WAIT already_armed', '')
        told = []
        for self.answer in (busy, fine, busy, busy, busy, fine):
            told.append(len(self.look()))
        self.assertEqual(told, [0, 0, 0, 1, 0, 0])

    def test_a_dry_run_only_has_the_gate_decide(self):
        self.answer = (5, 'HOLD board:NOT_READ:503\n', '')
        with mock.patch('builtins.print') as out:
            self.assertEqual((self.look(dry_run=True), self.look(dry_run=True)), ([], []))
        self.assertEqual(self.asked, [['K-1']] * 2)
        self.assertIn('HOLD board:NOT_READ:503', out.call_args.args[0])

    def test_the_tick_tells_the_conductor_and_the_user_also_without_github(self):
        self.answer = (1, '', 'TimeoutError: The read operation timed out')
        team = {'session': 's', 'roles': {'conductor': {'id': 'c0'}}}
        for error in (watch.GitHubError(0, 'no route'), TimeoutError('timed out')):
            with self.subTest(error), mock.patch.object(watch, 'read_team', return_value=team), \
                    mock.patch.object(watch, 'Cao') as cao, mock.patch.object(watch, 'notify_user') as notify, \
                    mock.patch.object(watch, 'GitHubApp', side_effect=error):
                cao.return_value.session_terminals.side_effect = watch.CaoError(0, 'down')
                cao.return_value.deliver.return_value = (True, None)
                self.store.write('alerts.json', {})
                watch.tick(self.cfg, self.store)
                watch.tick(self.cfg, self.store)
                [call] = cao.return_value.deliver.call_args_list
                self.assertIn('\n- GATE not_checked: K-1 pr#7', call.args[2])
                self.assertEqual([c.args[2] for c in notify.call_args_list if 'gate' in c.args[2]],
                                 ['[devloop] K-1: auto-merge is on and the gate cannot check it'])

    def test_the_pull_request_of_an_ended_story_still_wakes_nobody(self):
        self.write('K-2', state='abandoned', pr=8, armed={'head': 'h'})
        self.write('K-3', state='tasks', pr=None)
        gh = mock.Mock()
        gh.get.return_value = [{'number': n, 'user': {'login': 'owner'}, 'head': {'ref': f'story/K-{n}'}} for n in (8, 9)]
        self.assertEqual(watch.watched_prs(self.cfg, gh), [7, 9])


if __name__ == '__main__':
    unittest.main()
