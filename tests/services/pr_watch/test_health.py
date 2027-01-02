import itertools
import json
import os
import shlex
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from shared.alerts import notify_user
from services.pr_watch.health import evaluate as evaluate_health
from services.pr_watch.watch import (armed_stories, look_once, open_story_note, queue_wake, stopped_stories,
                                     watched_prs)
from shared.cao.api import Cao, CaoError
from shared.github.api import GitHubError
from shared.github.merge_decision import AUTO_MERGE_IS_NOT_ON
from shared.store import Store
from tests.helpers.github import GitHub

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
# Two answers of the gate while the record is in use: it found auto-merge off on GitHub, and it could not look.
FOUND_OFF, NO_LOOK = [(5, f'HOLD record_in_use\n{why}\n',
                       'hint: nothing was done, auto-merge is as it was: run this command again\n')
                      for why in (f'{AUTO_MERGE_IS_NOT_ON}: pr=7 state=OPEN', 'another merge gate is at work')]
LIMITS = {'idle_no_report_seconds': 600, 'processing_stall_seconds': 900, 'renotify_seconds': 1800,
          'poll_error_limit': 5, 'remind_seconds': 3600, 'idle_team_seconds': 600, 'no_progress_seconds': 7200}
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
    return evaluate_health(ROLES, terms, inbox_to or {}, inbox_from or {}, last_action, snaps or {}, now, LIMITS)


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
        inbox = {'developer': [msg('devloop-pr-watch', 30)]}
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
        inbox = {'conductor': [msg('d0', 15, text='DONE K-2')],
                 'filter': [msg('c0', 14, text='REVIEW K-2')]}
        findings, _ = evaluate(terminals={'c0': term('idle', active=14), 'r1': term('processing')},
                               inbox_to=inbox)
        self.assertEqual(findings, [])

    def test_conductor_ack_counts_as_action(self):
        inbox = {'conductor': [msg('devloop-pr-watch', 15, text='DEVLOOP WATCH')]}
        findings, _ = evaluate(terminals={'c0': term('idle', active=14)}, inbox_to=inbox,
                               last_action=NOW - timedelta(minutes=13))
        self.assertEqual(findings, [])


class StoppedStoryTest(unittest.TestCase):
    """A Story that stopped is reported to the person at once for each stop, and again every hour."""

    def stories(self, at='2026-12-18T00:06:00+00:00'):
        return {'K-1': {'blocked': {'reason': 'HUMAN_DECISION', 'note': 'One task is left: here or a new Story?',
                                    'at': at, 'step': 'tasks', 'pr': None}},
                'K-2': {'blocked': None}}

    def test_one_alert_for_each_stop(self):
        alerts = {}
        now = datetime(2026, 12, 18, 0, 10, tzinfo=timezone.utc)
        keys, new = stopped_stories({}, self.stories(), alerts, now, 3600)
        self.assertEqual(keys, ['story:K-1:2026-12-18T00:06:00+00:00'])
        self.assertEqual([(k, title) for k, title, _ in new], [(keys[0], '[devloop] K-1 stopped: HUMAN_DECISION')])
        self.assertIn('One task is left: here or a new Story?', new[0][2])
        alerts[keys[0]] = {'last_sent': '2026-12-18T00:10:00+00:00'}
        for minutes, told in ((59, []), (60, new)):
            later = now + timedelta(minutes=minutes)
            self.assertEqual(stopped_stories({}, self.stories(), alerts, later, 3600), (keys, told))
        again, new = stopped_stories({}, self.stories(at='2026-12-18T05:00:00+00:00'), alerts, now, 3600)
        self.assertEqual([k for k, _, _ in new], again)                                   # it stopped a second time
        self.assertNotEqual(again, keys)

    def test_the_pull_request_is_named(self):
        stories = self.stories()
        stories['K-1']['blocked'].update(reason='HUMAN_APPROVAL', step='pr', pr=7)
        self.assertIn('Pull request #7.', stopped_stories({}, stories, {}, NOW, 3600)[1][0][2])

    def test_the_alert_names_paca_and_has_the_link_beside_the_text(self):
        def alert(**paca):
            cfg = {'paca': dict({'enabled': True}, **paca)}
            [(_, _, body, *link)] = stopped_stories(cfg, self.stories(), {}, NOW, 3600)[1]
            return body.partition(' until ')[2], link
        self.assertEqual(alert(web_url='https://board.example.org'),
                         ('a person answers the conductor. In Paca: K-1', ['https://board.example.org/K-1']))
        self.assertEqual(alert(web_url='', url=''), ('a person answers the conductor.', []))


class OpenStoryNoteTest(unittest.TestCase):
    def test_what_a_person_does_on_the_board_when_the_conductor_cannot(self):
        paca = {'enabled': True, 'statuses': {'refinement': 'To refine'}}
        with mock.patch('services.pr_watch.watch.open_stories',
                        return_value={'K-1': {}, 'K-2': {'blocked': {'at': 'x'}}}):
            note = open_story_note({'paca': paca})
            self.assertTrue(note.startswith(' K-1 is open. If it cannot go on, set it to To refine in Paca'), note)
            self.assertIn('AGENT_FAILURE', note)
            self.assertEqual(open_story_note({'paca': dict(paca, enabled=False)}), ' K-1 is open.')


class ArmedStoryTest(unittest.TestCase):
    """The gate looks at every armed Story at every look, and what it did is told. The gate is a stand-in."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = {'kit': 'kit', 'state_dir': tmp.name, 'owner_login': 'owner', 'base_branch': 'main',
                    'watch': LIMITS, 'team': {'name': 'devloop'}}
        os.mkdir(os.path.join(tmp.name, 'stories'))
        self.store, self.alerts, self.counters, self.now = Store(self.cfg, 'watch'), {}, {}, NOW
        self.asked, self.answer = [], (0, 'WAIT already_armed\n', '')
        self.write('K-1', armed={'head': 'h'})
        gate = mock.patch('subprocess.run', side_effect=self.gate)
        gate.start()
        self.addCleanup(gate.stop)

    def write(self, key, state='pr', pr=7, **fields):
        with open(os.path.join(self.cfg['state_dir'], 'stories', key + '.json'), 'w') as fh:
            json.dump({'story': key, 'state': state, 'pr': pr, **fields}, fh)

    def gate(self, cmd, timeout, **_):
        self.assertEqual((cmd[1:4], timeout), ([os.path.join('kit', 'bin', 'devloop'), 'merge_gate', '--story'], 120))
        self.asked.append(cmd[4:])
        answer = self.answer[cmd[4]] if isinstance(self.answer, dict) else self.answer      # one for each Story, or all
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(cmd, *answer)

    def look(self, minutes=5, **flags):
        """One look, so many minutes after the last: [(wake line, title, body)] of what is told now."""
        self.now += timedelta(minutes=minutes)
        keys, new = armed_stories(self.cfg, self.store, self.alerts, self.counters, self.now, 1800, **flags)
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

    def test_a_turn_off_while_the_record_was_in_use_is_told_once_when_the_record_has_it(self):
        turned_off = (0, 'DISARMED pr=7 while the record was in use: story_blocked:DEPENDENCY\n', '')
        for self.answer in (turned_off, FOUND_OFF, FOUND_OFF):      # it is only kept, the record still says armed
            self.assertEqual(self.look(), [])
        self.write('K-1', turned_off={'head': 'h', 'at': '2026-12-24T10:00:00Z',
                                      'why': 'record_in_use story_blocked:DEPENDENCY'})
        self.assertEqual([line for line, *_ in self.look()],
                         ['- GATE turned_off: K-1 pr#7 record_in_use story_blocked:DEPENDENCY'])
        self.assertEqual((self.look(), self.look(60)), ([], []))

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

    def test_a_look_that_found_auto_merge_off_is_none_of_two_in_a_row(self):
        failed, told = (1, '', 'GitHubError: github 0: no route\n'), []
        for self.answer in (NO_LOOK, FOUND_OFF, NO_LOOK, NO_LOOK, FOUND_OFF, NO_LOOK, NO_LOOK, FOUND_OFF, failed):
            told.append(len(self.look()))
        self.assertEqual(told, [0, 0, 0, 1, 0, 0, 1, 0, 1])

    def test_a_story_with_auto_merge_off_hides_no_other_that_the_gate_could_not_look_at(self):
        self.write('K-2', armed={'head': 'h'})
        for off, other in (('K-1', 'K-2'), ('K-2', 'K-1')):
            with self.subTest(off):
                self.answer, self.counters = {off: FOUND_OFF, other: NO_LOOK}, {}
                self.assertEqual(self.look(), [])
                [(line, *_)] = self.look()
                self.assertIn(f'GATE not_checked: {other} ', line)

    def test_a_failure_after_a_record_in_use_is_told_too(self):
        told = []
        for self.answer in ((5, 'HOLD record_in_use', ''), (5, 'HOLD record_in_use', ''), (1, 'HOLD x', 'FAILED disarm')):
            told += [line.split(' is on: ')[1] for line, *_ in self.look()]
        self.assertEqual(told, ['HOLD record_in_use', 'HOLD x; FAILED disarm'])

    def test_a_dry_run_only_has_the_gate_decide(self):
        self.answer = (5, 'HOLD board:NOT_READ:503\n', '')
        with mock.patch('builtins.print') as out:
            self.assertEqual((self.look(dry_run=True), self.look(dry_run=True)), ([], []))
        self.assertEqual(self.asked, [['K-1']] * 2)
        self.assertIn('HOLD board:NOT_READ:503', out.call_args.args[0])

    def tick(self, github=TimeoutError('timed out'), cao_read=TimeoutError('timed out'), deliver=((True, None),), took=True,
             dry_run=False):
        """One tick without CAO's status and GitHub: (the wakes given to CAO, the titles of the user's alerts)."""
        team = {'session': 's', 'roles': {'conductor': {'id': 'c0'}}}
        with mock.patch('services.pr_watch.watch.read_team', return_value=team), \
                mock.patch.object(Cao, 'session_terminals', side_effect=cao_read), \
                mock.patch.object(Cao, 'deliver', side_effect=deliver) as given, \
                mock.patch('services.pr_watch.watch.notify_user', return_value=took) as notify, \
                mock.patch('services.pr_watch.watch.GitHubApp', side_effect=github):
            look_once(self.cfg, self.store, dry_run)
        self.bodies = [c.args[3] for c in notify.call_args_list]
        return [c.args[2] for c in given.call_args_list], [c.args[2] for c in notify.call_args_list]

    def test_the_tick_tells_the_conductor_and_the_user_also_without_github(self):
        self.answer = (1, '', 'TimeoutError: The read operation timed out')
        for github, cao in ((GitHubError(0, 'no route'), CaoError(0, 'refused')), (TimeoutError(), TimeoutError())):
            with self.subTest(cao):
                self.store.write('alerts.json', {})
                self.store.write('counters.json', {'github_errors': 0, 'cao_errors': 0})
                [wake], alerts = self.tick(github, cao)
                self.assertIn('\n- GATE not_checked: K-1 pr#7', wake)
                self.assertEqual(alerts, ['[devloop] K-1: auto-merge is on and the gate cannot check it'])
                self.assertEqual(self.tick(github, cao),
                                 ([], ['[devloop] devloop-pr-watch cannot reach the CAO server']))

    def test_the_alert_names_the_conductor_as_its_window_does(self):
        self.answer = (0, 'WAIT already_armed', '')
        self.assertEqual(self.tick(cao_read=lambda session: []), ([], ['[devloop] the conductor needs attention']))
        self.assertIn('devloop-conductor (c0) is `gone`: ', self.bodies[0])

    def test_a_cao_that_hangs_does_not_keep_the_alert_from_the_user(self):
        self.write('K-1', turned_off={'head': 'h', 'at': '2026-12-24T10:00:00Z', 'why': 'HOLD x'})
        [wake], alerts = self.tick(deliver=TimeoutError('timed out'))
        self.assertEqual(alerts, ['[devloop] K-1: auto-merge is not on any more'])
        self.assertEqual(self.tick()[0], [wake])                  # the conductor gets it when CAO answers again

    def test_a_dry_run_prints_the_waiting_messages_and_leaves_them_for_the_next_look(self):
        def files():
            return {path: path.read_bytes() for path in Path(self.cfg['state_dir']).rglob('*') if path.is_file()}
        self.write('K-1', state='tasks', pr=None)
        reads = {'github': lambda cfg: GitHub(), 'cao_read': lambda session: []}
        queue_wake(self.store, 'first')
        queue_wake(self.store, 'second')
        self.tick(**reads, deliver=TimeoutError('timed out'))       # both wait, and every file of the state is there
        before, log = files(), Path(self.store.path('log.md'))
        with mock.patch('builtins.print') as out:
            self.assertEqual(self.tick(**reads, dry_run=True)[0], [])
        self.assertEqual([c.args[0] for c in out.call_args_list],
                         ['DRY deliver to conductor:\nfirst', 'DRY deliver to conductor:\nsecond'])
        after = files()
        old_log, new_log = before.pop(log), after.pop(log)
        self.assertEqual(after, before)
        self.assertTrue(new_log.startswith(old_log))
        self.assertRegex(new_log[len(old_log):].decode(), r'\A- [^\n]* UTC tick: [^\n]* \(dry run\)\n\Z')
        self.assertEqual(self.tick(**reads, deliver=((True, None),) * 2)[0], ['first', 'second'])
        self.assertEqual(Path(self.store.path('pending.jsonl')).read_text(), '')

    def test_a_refused_token_file_is_a_failed_read_of_cao_and_no_message_is_lost(self):
        path = os.path.join(self.cfg['state_dir'], 'cao.env')
        with open(path, 'w') as fh:
            fh.write('CAO_AUTH_LOCAL_TOKEN=zq7\n')
        os.chmod(path, 0o640)
        self.cfg['cao'] = {'token_env_file': path}
        self.write('K-1', turned_off={'head': 'h', 'at': '2026-12-24T10:00:00Z', 'why': 'HOLD x'})
        self.write('K-2', state='tasks', pr=None, blocked={'reason': 'HUMAN_DECISION', 'at': 'x', 'step': 'tasks'})
        refused = ('cao.token_env_file cannot be read or is open to group or others; it needs mode 0600 and the user '
                   'who runs the kit as its owner')
        with mock.patch.dict('os.environ', CAO_AUTH_LOCAL_TOKEN=''):
            self.assertEqual(self.tick(), ([], ['[devloop] K-1: auto-merge is not on any more',
                                                '[devloop] K-2 stopped: HUMAN_DECISION']))
            self.assertEqual(self.tick(), ([], ['[devloop] devloop-pr-watch cannot reach the CAO server']))
            self.assertIn(f'2 times in a row ({refused}).', self.bodies[0])
            with open(self.store.path('log.md')) as fh:
                self.assertIn(f'CAO read failed (1): {refused}\n', fh.read())
            os.chmod(path, 0o600)
            [wake], _ = self.tick()             # what the first look found for the conductor
        self.assertIn('\n- GATE turned_off: K-1 pr#7 HOLD x\n', wake)

    def test_with_a_refused_token_file_only_a_dry_run_prints_the_waiting_messages(self):
        path, pending = Path(self.cfg['state_dir'], 'cao.env'), Path(self.store.path('pending.jsonl'))
        path.write_text('CAO_AUTH_LOCAL_TOKEN=zq7\n')
        path.chmod(0o640)
        self.cfg['cao'] = {'token_env_file': str(path)}
        self.write('K-1', state='tasks', pr=None)
        queue_wake(self.store, 'first')
        queue_wake(self.store, 'second')
        waiting = pending.read_bytes()
        with mock.patch.dict('os.environ', CAO_AUTH_LOCAL_TOKEN=''):
            for dry_run, printed in ((True, ['DRY deliver to conductor:\nfirst', 'DRY deliver to conductor:\nsecond']),
                                     (False, [])):
                with self.subTest(dry_run=dry_run), mock.patch('builtins.print') as out:
                    self.assertEqual(self.tick(dry_run=dry_run)[0], [])
                    self.assertEqual([c.args[0] for c in out.call_args_list], printed)
                    self.assertEqual(pending.read_bytes(), waiting)
            path.chmod(0o600)
            self.assertEqual(self.tick(deliver=((True, None),) * 2)[0], ['first', 'second'])

    def test_a_wrong_cao_setting_does_not_keep_the_gate_from_looking(self):
        for name in ('api', 'token_env', 'token_env_file'):
            self.cfg['cao'], self.asked = {name: ['x']}, []
            with mock.patch.dict('os.environ', CAO_AUTH_LOCAL_TOKEN=''), \
                    self.assertRaises((AttributeError, TypeError)):
                look_once(self.cfg, self.store)
            self.assertEqual(self.asked, [['K-1', '--guard']], name)

    def test_an_alert_that_no_channel_took_is_sent_again(self):
        self.write('K-1', turned_off={'head': 'h', 'at': '2026-12-24T10:00:00Z', 'why': 'HOLD x'})
        sent = [sum('any more' in title for title in self.tick(took=took)[1]) for took in (False, False, True, True)]
        self.assertEqual(sent, [1, 1, 1, 0])

    def test_the_pull_request_of_an_ended_story_still_wakes_nobody(self):
        self.write('K-2', state='abandoned', pr=8, armed={'head': 'h'})
        self.write('K-3', state='tasks', pr=None)
        gh = mock.Mock()
        gh.get.return_value = [{'number': n, 'user': {'login': 'owner'}, 'head': {'ref': f'story/K-{n}'}} for n in (8, 9)]
        self.assertEqual(watched_prs(self.cfg, gh), [7, 9])


class NotifyTest(unittest.TestCase):
    def test_it_says_whether_a_channel_took_the_alert(self):
        cfg = {'kit': 'kit', 'owner_login': 'owner', 'watch': {'notify_webhook_env': 'HOOK'}}
        for issue, hook, command in itertools.product((True, False), repeat=3):
            with self.subTest(issue=issue, hook=hook, command=command), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.dict(os.environ, HOOK='http://127.0.0.1:9/x'), \
                    mock.patch('shared.alerts.GitHubApp', return_value=GitHub()) as app, \
                    mock.patch('urllib.request.urlopen', side_effect=None if hook else OSError('refused')):
                app.return_value.down = None if issue else GitHubError(500, 'no')
                cfg['watch']['notify_command'] = 'true' if command else 'false'
                cfg['state_dir'] = tmp
                self.assertEqual(notify_user(cfg, Store(cfg, 'watch'), 't', 'b'), issue or hook or command)

    def test_the_log_says_why_github_did_not_take_it_and_the_command_is_still_tried(self):
        cfg = {'owner_login': 'owner', 'watch': {'notify_command': 'true'}}
        email = 'dana@' + 'board-team.test'
        for title, down, words in (
                ('t', GitHubError(403, 'no'), 'FAILED issue: github 403: no\nhint: check the App permissions in '),
                ('t', GitHubError(502, 'a\r\nb\rc'), 'FAILED issue: github 502: a\nb\nc, command'),
                ('t', TimeoutError('timed out'), 'Traceback (most recent call last):\n  File "'),
                (f'for {email}', None, 'REFUSED leak_check in --title')):
            with self.subTest(words), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch('shared.alerts.GitHubApp', return_value=GitHub()) as app:
                app.return_value.down = down
                store = Store({**cfg, 'state_dir': tmp}, 'watch')
                self.assertTrue(notify_user(cfg, store, title, 'b'))
                with open(store.path('log.md'), newline='') as fh:       # a CR stays one
                    log = fh.read()
                self.assertIn(f'-> github_failed:{words}', log)
                self.assertTrue(log.endswith(', command\n'), log)
                self.assertEqual(app.return_value.posted, [])

    def test_only_github_gets_the_body_with_lf_line_breaks(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch('shared.alerts.GitHubApp', return_value=GitHub()) as app:
            cfg = {'state_dir': tmp, 'owner_login': 'owner', 'watch': {'notify_command': f'cat >{shlex.quote(tmp)}/alert'}}
            notify_user(cfg, Store(cfg, 'watch'), 't', 'one\r\ntwo\rthree')
            alert = Path(tmp, 'alert').read_bytes()
        self.assertEqual(app.return_value.posted, [('/issues', {'title': 't', 'body': '@owner one\ntwo\nthree\n'})])
        self.assertEqual(alert, b't\n@owner one\r\ntwo\rthree\n')

    def bodies(self, web, switch, note='Here or new?'):
        """What GitHub, the webhook and the command get of a stopped Story, through a tick of devloop-pr-watch."""
        got, github = [], GitHub()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, HOOK='http://127.0.0.1:9/x'), \
                mock.patch('shared.alerts.GitHubApp', return_value=github), \
                mock.patch('urllib.request.urlopen', side_effect=lambda req, **_: (
                    got.append(json.loads(req.data)['text']), mock.Mock())[1]), \
                mock.patch('services.pr_watch.watch.GitHubApp', side_effect=GitHubError(0, 'no route')), \
                mock.patch('services.pr_watch.watch.open_stories', return_value={'K-1': {'blocked': {
                    'reason': 'HUMAN_DECISION', 'note': note, 'at': 'x', 'step': 'tasks', 'pr': None}}}):
            cfg = {'kit': 'kit', 'state_dir': tmp, 'owner_login': 'owner', 'base_branch': 'main',
                   'watch': {**LIMITS, 'notify_webhook_env': 'HOOK', 'notify_command': f'cat >>{shlex.quote(tmp)}/alert'},
                   'paca': {'enabled': True, 'web_url': web}, 'doc_tasks': {'board_links': switch}}
            look_once(cfg, Store(cfg, 'watch'))
            got.append(Path(tmp, 'alert').read_text())
        [(path, issue)] = github.posted
        self.assertEqual(path, '/issues')
        got.insert(0, issue['body'])
        self.assertEqual(len(got), 3)
        for text in got:
            self.assertIn('In Paca: K-1', text)
        return got

    def test_only_with_the_switch_on_does_github_get_the_boards_address(self):
        web = 'https://board.example.org'
        for switch in (False, True):
            github, *direct = self.bodies(web, switch, f'Here or new? See {web}/K-9, not {web}.uk/K-9')
            self.assertEqual(f'{web}/' in github, switch)
            self.assertIn(f', not {web}.uk/K-9', github)
            self.assertTrue(all('Here or new?' in text for text in (github, *direct)))
            self.assertEqual(github.endswith(f'In Paca: K-1 {web}/K-1\n'), switch)
            for text in direct:
                self.assertTrue(text.strip().endswith(f'In Paca: K-1 {web}/K-1'), text)

    def test_a_private_address_keeps_the_question_and_stays_off_github(self):
        web = 'http://100.64.' + '0.1:3000'
        for switch in (False, True):
            github, *direct = self.bodies(web, switch)
            self.assertNotIn('100.64', github)
            self.assertTrue(all('Here or new?' in text for text in (github, *direct)))
            for text in direct:
                self.assertTrue(text.strip().endswith(f'In Paca: K-1 {web}/K-1'), text)

    def test_a_note_that_is_withheld_still_names_paca(self):
        web, email = 'https://board.example.org', 'dana@' + 'board-team.test'
        for switch in (False, True):
            github, *direct = self.bodies(web, switch, f'May {email} have it?')
            for text in (github, *direct):
                self.assertIn('details withheld', text)
                self.assertNotIn(email, text)
            for text in direct:
                self.assertTrue(text.strip().endswith(f'In Paca: K-1 {web}/K-1'), text)
            self.assertEqual(f'{web}/K-1' in github, switch)


if __name__ == '__main__':
    unittest.main()
