"""The rules for a team that stands still, with plain values and a clock: each row of a table is one case."""
import unittest
from datetime import datetime, timedelta, timezone

from services.pr_watch.standstill import ReceiverNotes, find_idle_team, find_standstills_of_open_stories

NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
CFG = {'watch': {'idle_team_seconds': 600, 'no_progress_seconds': 7200, 'remind_seconds': 3600},
       'paca_receiver': {'open_within_seconds': 900}}


def ago(minutes):
    return (NOW - timedelta(minutes=minutes)).strftime('%Y-%m-%dT%H:%M:%SZ')


def agents(conductor='idle', developer='idle', since=60):
    return {role: {'status': status, 'since': ago(since)} for role, status in
            (('conductor', conductor), ('developer', developer)) if status}


class OpenStoryTest(unittest.TestCase):
    def find(self, minutes, agents=agents(), pull_requests=None, active=(), unpaused=None, **fields):
        """The key of what is found, `told` when another alert said it, and what cannot be decided."""
        story = {'history': [{'at': ago(200), 'event': 'open'},
                             {'at': ago(minutes), 'event': 'task', 'task': 'K-2', 'status': 'review'}], **fields}
        unpaused_at = unpaused and NOW - timedelta(minutes=unpaused)
        found, undecided = find_standstills_of_open_stories({'K-1': story}, agents, pull_requests, active, unpaused_at,
                                                            None, NOW, CFG['watch'])
        self.words = ''.join(standstill.body for standstill in found)
        return [(s.key, 'told') if s.is_told else s.key for s in found] + sorted(undecided)

    def test_what_is_found(self):
        def pull_request(state='open', auto_merge=False, **checks):
            return {'7': {'state': state, 'auto_merge': auto_merge, 'checks': checks, 'required': ['ci', 'final']}}
        nobody, no_progress = ['nobody_works:K-1'], ['no_progress:K-1']
        merged = pull_request('closed', auto_merge=True)
        for expected, minutes, case in (
                ([], 9, {}), (nobody, 10, {}), (nobody, 119, {}), (no_progress, 120, {}),
                ([], 60, {'agents': agents(developer='processing')}), ([], 60, {'agents': agents(since=9)}),
                (nobody, 60, {'agents': {}}), (no_progress, 120, {'agents': agents(developer='processing')}),
                (['nobody_works'], 60, {'agents': None}), (no_progress, 120, {'agents': None}),
                ([], 150, {'blocked': {'reason': 'DEPENDENCY'}}), (['no_progress', 'nobody_works'], 0, {'history': []}),
                (['no_progress', 'nobody_works'], 0, {'history': [{'at': 'x'}]}),
                ([], 150, {'unpaused': 9}), (nobody, 150, {'unpaused': 10}), (no_progress, 150, {'unpaused': 120}),
                ([], 60, {'pr': 7, 'pull_requests': pull_request(ci='pending')}),
                (no_progress, 120, {'pr': 7, 'pull_requests': pull_request(ci='pending')}),
                (nobody, 60, {'pr': 7, 'pull_requests': pull_request(ci='success', other='pending')}),
                ([], 60, {'pr': 7, 'pull_requests': pull_request(auto_merge=True)}),
                (nobody, 60, {'pr': 7, 'pull_requests': merged, 'armed': {'head': 'h'}}),
                (nobody, 60, {'pr': 7, 'pull_requests': pull_request(ci='success'), 'gate_wait': ago(1)}),
                (['nobody_works'], 60, {'pr': 7}), (nobody, 60, {'pr': 7, 'pull_requests': {}}),
                ([(nobody[0], 'told')], 60, {'active': {'health:conductor:waiting_user'}}),
                ([(no_progress[0], 'told')], 150, {'active': {'health:conductor:gone'}}),
                (nobody, 60, {'active': {'health:developer:gone', 'gate:K-1:x', 'watch:cao_unreachable'}})):
            with self.subTest(case, minutes=minutes):
                self.assertEqual(self.find(minutes, **case), expected)

    def test_the_alert_has_the_last_step_and_its_time(self):
        self.find(60)
        self.assertIn(f'no entry for 60 minutes. The last step was `task K-2 review` at {ago(60)}.', self.words)


class IdleTeamTest(unittest.TestCase):
    def find(self, minutes=11, agents=agents(), has_team=True, active=(), records=(), not_before=None, problem='',
             waits=(), alerts=(), clearing=None, mark=(), claims=(), last_pass=None):
        """The reason of the idle team, with `told` when another alert said it."""
        if last_pass is None:
            last_pass = {'at': ago(1), 'problem': problem, 'startable_story': {'key': 'K-8', 'since': ago(minutes)}}
        clearing_file = dict(mark, **({'clearing': clearing} if clearing else {}))
        notes = ReceiverNotes(last_pass, dict(waits), dict(alerts), clearing_file, claims)
        found, undecided = find_idle_team(notes, records, has_team, agents, active,
                                          not_before and NOW - timedelta(minutes=not_before), NOW, CFG)
        self.assertLessEqual(len(found), 1)
        for self.standstill in found:
            self.assertTrue(self.standstill.key.startswith('idle_team:K-8:'))
            return self.standstill.key.removeprefix('idle_team:K-8:') + ' told' * self.standstill.is_told
        return sorted(undecided)

    def test_when_a_story_counts_as_waiting(self):
        def clearing(state, asked=15, story='K-8'):
            return {'id': 'ab12', 'story': story, 'state': state, 'asked_at': ago(asked)}
        waits, claim = {'story': 'K-8', 'since': ago(15)}, {'story': 'K-8', 'claim': 'c1'}
        for expected, case in (
                ([], {'minutes': 9}), ('unknown', {'minutes': 10}), ([], {'records': {'K-8': {}}}),
                ('unknown', {'records': {'K-7': {}}}), ([], {'minutes': 60, 'not_before': 9}),
                ([], {'last_pass': {'startable_story': None}}), (['idle_team'], {'last_pass': {}}),
                (['idle_team'], {'last_pass': {'startable_story': ['K-8']}}),
                *((['idle_team'], {'last_pass': {'startable_story': {'key': 'K-8', 'since': since}}})
                  for since in ('2026-13-01T00:00:00Z', 5)),
                *(([], {'minutes': 60, 'clearing': clearing(name, 14)}) for name in ('asked', 'saved', 'clearing')),
                ('clearing', {'minutes': 60, 'clearing': clearing('asked')}),
                ([], {'minutes': 60, 'waits': {**waits, 'since': ago(14)}, 'clearing': clearing('asked')}),
                *(('unknown', {'clearing': clearing(state), 'waits': waits}) for state in ('cleared', 'skipped')),
                ('clearing_failed', {'clearing': clearing('failed')}),
                ('unknown', {'clearing': clearing('asked', story='K-7'), 'waits': {'story': 'K-7'}}),
                ([], {'waits': waits}), ('clearing', {'minutes': 15, 'waits': waits}),
                ([], {'waits': waits, 'clearing': clearing('cleared', story='K-7')}),
                ('unknown', {'clearing': clearing('asked'), 'mark': {'skip': {'by': 'dana'}}}),
                ([], {'minutes': 60, 'claims': [{**claim, 'updated_at': ago(9)}]}),
                ('not_opened', {'minutes': 60, 'claims': [{**claim, 'updated_at': ago(10)}]})):
            with self.subTest(case):
                self.assertEqual(self.find(**case), expected)

    def test_the_reason_and_which_other_alert_stands_in_for_it(self):
        wait = {'waits': {'story': 'K-8', 'since': ago(18)}}
        failed = {'clearing': {'id': 'ab12', 'story': 'K-8', 'state': 'failed'}}
        claim = {'claims': [{'story': 'K-8', 'claim': 'c1', 'updated_at': ago(20)}]}
        error, conductor = {'problem': 'paca 503: down'}, 'health:conductor:error'
        for reason, case, by_receiver, by_look, others in (
                ('no_team', {'has_team': False, 'agents': None}, 'team', None, ('failing', conductor)),
                ('conductor_not_running', {'agents': agents(None)}, 'team', 'health:conductor:gone', ('failing',)),
                ('conductor_not_running', {'agents': agents('error')}, 'team', conductor, ('open:c1',)),
                ('error:paca', error, 'failing', None, ('clearing:ab12', conductor, 'watch:cao_unreachable')),
                ('error:cao', {'problem': 'cao 0: no'}, 'failing', 'watch:cao_unreachable', ('watch:github_errors',)),
                ('error:GitHub', {'problem': 'GitHub cannot be read: x'}, 'failing', 'watch:github_errors', ()),
                ('not_opened', claim, 'open:c1', conductor, ('open:c2', 'health:developer:gone')),
                ('clearing_failed', failed, 'clearing:ab12', None, ('clearing:cd34', 'clearing:K-8:x', conductor)),
                ('clearing', wait, f'clearing:K-8:{ago(18)}', conductor,
                 (f'clearing:K-8:{ago(44)}', f'clearing:K-7:{ago(18)}', 'clearing:ab12')),
                ('unknown', {}, None, None, ('failing', 'story:K-7:x', conductor))):
            with self.subTest(reason, **case):
                case = {'minutes': 20, **case}
                self.assertEqual(self.find(**case), reason)
                self.assertEqual(self.find(**case, alerts={name: ago(5) for name in others}, active=others), reason)
                if by_receiver:
                    self.assertEqual([self.find(**case, alerts={by_receiver: at}) for at in (ago(59), ago(60), 'x')],
                                     [f'{reason} told', reason, reason])
                if by_look:
                    self.assertEqual(self.find(**case, active={by_look}), f'{reason} told')
        old = {'profile:run bin/devloop team install': ago(60)}
        self.assertEqual([self.find(alerts=old), self.find(alerts=dict.fromkeys(old, ago(5)))],
                         ['old_profiles', 'old_profiles told'])
        self.assertEqual(self.find(agents=None, alerts={'team': ago(60)}), 'conductor_not_running')

    def test_the_alert_has_the_story_its_wait_and_the_reason(self):
        claims = [{'story': 'K-8', 'claim': 'c1', 'updated_at': ago(10)}]
        for case, words in (({}, 'no known reason'), ({'problem': 'paca 503: down'}, 'failed with `paca 503: down`'),
                            ({'claims': claims}, 'the conductor got it and has not opened it')):
            self.find(60, **case)
            self.assertEqual(self.standstill.title, '[devloop] the team is idle, and K-8 could start')
            self.assertIn(f'K-8 has waited since {ago(60)}, for 60 minutes, and no Story is open', self.standstill.body)
            self.assertIn(f'{words}. The last pass of devloop-paca-receiver was at {ago(1)}.', self.standstill.body)


if __name__ == '__main__':
    unittest.main()
