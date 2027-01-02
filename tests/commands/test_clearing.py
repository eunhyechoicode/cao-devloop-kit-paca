"""commands/clearing.py: the seven sessions are cleared once, when it is safe and the conductor has answered; and how
services/paca_receiver/handover.py does that before it hands a Story over. CAO is the stand-in of
tests/helpers/cao.py with seven sessions; no real CAO and no real session."""
import contextlib
import fcntl
import io
import itertools
import json
import os
import re
import sys
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from tests.helpers.cao import Cao
from tests.helpers.receiver import BoardCase, Killed, Passes, settings
from tests.helpers.github import GitHub
from tests.helpers.paca import uid
from tests.helpers.story import ROOT, S, StoryCase, sha
from commands.clearing import main
from commands.team import do_status, do_up
from shared.fill_templates import render, template_path
from services.paca_receiver.clearing_before_story import clearing_can_go_on, take_next_clearing_step
from services.paca_receiver.follow_up_claim import is_overdue  # noqa: F401 - its utcnow is patched here
from services.paca_receiver.handover import hand_over_next_story  # noqa: F401 - a name in it is patched here
from shared.cao.api import Cao as RealCao, CaoError
from shared.clock import utcnow
from shared.connections import CAO_REQUEST_TIMEOUT_SECONDS
from shared.program_state import PACA_RECEIVER
from shared.settings import Settings, load
from shared.story.claims import Claims
from shared.team.clear_sessions import (ROLE_QUESTION, ClearingMustWait, clear_sessions, get_or_start_clearing,
                                        use_up_skip_mark, why_clearing_must_wait)
from shared.team.clearing_state import change_clearing_file, read_clearing_file
from shared.team.installed_profiles import installed_profile
from shared.team.record import has_agent_with_old_role, read_team
from shared.team.roles import ROLE_ORDER

LAST = ROLE_ORDER[-1]


class Sessions(Cao):
    """A turn is over after three looks at its session, and the first one still shows the status before it. `fail`:
    (number of a call of type_in, when, error). `hook` hears of a question before it is answered."""

    def __init__(self):
        super().__init__()
        self.terminals = ['t0']
        self.all = {role: {'id': f't{n}', 'status': 'completed', 'output_generation': 9, 'last_active': 'before',
                           'knows': 'the Story before', 'last': 'done', 'role': role, 'turn': 0, 'typed': ''}
                    for n, role in enumerate(ROLE_ORDER)}
        self.typed, self.too_early, self.calls, self.fail, self.sleeps = [], [], 0, None, lambda: None
        self.hook = lambda name, role: None

    def role(self, terminal):
        return next((role for role, session in self.all.items() if session['id'] == terminal), None)

    def inbox(self, terminal, limit, sender_id=None):
        self.hook('inbox', self.role(terminal))
        return super().inbox(terminal, limit, sender_id)

    def terminal(self, terminal):
        if self.down:
            raise self.down
        if not self.role(terminal):
            raise CaoError(404, 'not found')
        self.hook('terminal', self.role(terminal))
        found = self.all[self.role(terminal)]
        if found['turn']:
            found['turn'] -= 1
            found['output_generation'] += 1
            found['status'] = ('processing' if found['turn'] == 1 else found['status'] if found['turn']
                               else 'completed' if found['last'] else 'idle')
        return {key: found[key] for key in ('id', 'status', 'output_generation', 'last_active')}

    def type_in(self, terminal, text):
        self.calls += 1
        number, when, error = self.fail or (0, '', None)
        if (number, when) == (self.calls, 'before'):
            raise error
        role, session = self.role(terminal), self.all[self.role(terminal)]
        self.typed.append((role, text))
        self.too_early += [role] * bool(session['turn'])
        session.update(last_active=f'input {self.calls}', turn=3)
        if session['typed'] + text == '/clear':
            session.update(knows='', last='')
        elif text == '/clear':
            session['last'] = 'I cannot run that.'
        else:
            session['last'] = f"{re.search('[0-9a-f]{8}', text)[0]} {session['role']}"
        if (number, when) == (self.calls, 'after'):
            raise error

    def last_message(self, terminal):
        self.hook('last_message', self.role(terminal))
        return self.all[self.role(terminal)]['last']

    def cleared(self):
        return [role for role, text in self.typed if text == '/clear']


class Seven(Passes):
    def setUp(self):
        super().setUp()
        self.fresh()
        self.cfg, team = Settings(self.cfg), self.cfg.get('team', {})
        self.cfg.files = {'workplace.toml': {'team': {'name': 'devloop'}}, 'workplace.local.toml': {}}
        self.cfg['team'] = {role: team.get(role, {}) for role in ROLE_ORDER} | {'name': 'devloop'}
        for patch in (mock.patch('time.sleep', lambda seconds: seconds and self.cao.sleeps()),
                      mock.patch.dict(os.environ, dict.fromkeys(('CAO_HOME_DIR', 'HOME'), self.cfg['state_dir']))):
            patch.start()
            self.addCleanup(patch.stop)

    def fresh(self):
        """Seven sessions after a Story, and no clearing yet."""
        self.cao = Sessions()
        self.team({role: {'id': s['id'], 'profile': f'devloop-{role}',       # none is installed in this home
                          'provider': 'codex' if 'reviewer' in role else 'claude_code'}
                   for role, s in self.cao.all.items()}, [s['id'] for s in self.cao.all.values()])
        with change_clearing_file(self.cfg) as data:
            data.clear()

    def team(self, roles, with_new_roles=()):
        with open(os.path.join(self.cfg['state_dir'], 'team.json'), 'w') as fh:
            json.dump({'session': 'cao-devloop', 'roles': roles, 'terminals_with_new_roles': with_new_roles}, fh)

    def run_command(self, *argv):
        """What a command prints, or the one line with which it refuses."""
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                main(argv, self.cfg)
        except SystemExit as exc:
            self.assertEqual(out.getvalue(), '')
            return str(exc.code)
        return out.getvalue().strip()

    def answered(self):
        """A clearing with the conductor's answer, which is the last thing that it did."""
        row = get_or_start_clearing(self.cfg, self.cao, 'DEV-8')
        line = self.run_command('saved', row['id']).rpartition(': ')[2]
        self.cao.all['conductor']['last'] = f'All is on the board.\n\n`{line}`\n'
        return row['id']

    def waits(self, reason, function, *args):
        with self.assertRaises(ClearingMustWait) as caught:
            function(self.cfg, self.cao, *args)
        self.assertIn(reason, str(caught.exception))

    def message(self, status, sender='x', role=LAST):
        self.cao.deliver(self.cao.all[role]['id'], sender, 'm')
        self.cao.messages[0]['status'] = status


class ClearingTest(Seven, BoardCase):
    # The way through ------------------------------------------------------------------
    def test_seven_sessions_are_cleared_once(self):
        row = get_or_start_clearing(self.cfg, self.cao, 'DEV-8')
        self.assertEqual((row['story'], row['state']), ('DEV-8', 'asked'))
        self.waits('the conductor has not answered', clear_sessions)
        self.assertEqual(self.cao.typed, [])
        self.assertEqual(self.run_command('saved', row['id'], '--stories', 'DEV-12', 'DEV-13', '--notes'),
                         f"SAVED {row['id']} stories=DEV-12,DEV-13 notes=yes\n"
                         f"Do nothing more and end your turn with this line: SAVED {row['id']}")
        self.cao.all['conductor']['last'] = f"SAVED {row['id']}"
        self.assertEqual(read_clearing_file(self.cfg)['clearing']['state'], 'saved')
        self.assertEqual(clear_sessions(self.cfg, self.cao)['state'], 'cleared')
        question = ROLE_QUESTION.format(row['id'])
        self.assertEqual(self.cao.typed, [(role, text) for role in ROLE_ORDER for text in ('/clear', question)])
        self.assertEqual(({s['knows'] for s in self.cao.all.values()}, self.cao.too_early), ({''}, []))
        self.assertEqual(self.run_command('status'), f"CLEARING {row['id']} story=DEV-8 state=cleared cleared=7/7")
        row = read_clearing_file(self.cfg)['clearing']
        self.assertEqual([(role, s['step'], set(s)) for role, s in row['sessions'].items()],
                         [(role, 'cleared', {'step', 'at'}) for role in ROLE_ORDER])
        self.assertRegex(' '.join(s['at'] for s in row['sessions'].values()), r'^(\d{4}-\d\d-\d\dT[\d:]{8}Z ?){7}$')
        self.waits('the conductor has not answered', clear_sessions)
        self.assertNotEqual(get_or_start_clearing(self.cfg, self.cao, 'DEV-9')['id'], row['id'])

    def test_one_that_runs_serves_the_story_that_is_next_now(self):
        clearing_id = self.answered()
        row = get_or_start_clearing(self.cfg, self.cao, 'DEV-9')
        self.assertEqual((row['id'], row['state'], row['story']), (clearing_id, 'saved', 'DEV-9'))

    # When it is safe ------------------------------------------------------------------
    def test_what_keeps_the_sessions_as_they_are(self):
        message = self.message
        def prints():
            self.cao.all[LAST]['output_generation'] += 1
        cases = [('the kit is paused', lambda: self.pause(True)),
                 ('DEV-3 is not closed', lambda: self.record('DEV-3', 'pr')),
                 (f'devloop-{LAST} is not in state/team.json', lambda: self.team(
                     {r: {'id': s['id']} for r, s in self.cao.all.items() if r != LAST})),
                 (f'devloop-{LAST} is gone', lambda: self.cao.all.pop(LAST)),
                 ('devloop-conductor did not get message 1 (pending)', lambda: message('pending', role='conductor')),
                 (f'devloop-{LAST} did not get message 1 (failed)',
                  lambda: (message('failed'), message('delivered', 'y'))),
                 (f'devloop-{LAST} did not get message 2 (failed)', lambda: (message('delivered'), message('failed')))]
        cases += [(f'devloop-{LAST} is {status}', lambda status=status: self.cao.all[LAST].update(status=status))
                  for status in ('processing', 'waiting_user_answer', 'unknown', 'error')]
        # A person typed in its window: CAO still says `completed`, but it prints.
        later = cases + [(f'devloop-{LAST} is working', prints)]
        cases += [(reason, lambda cause=cause: setattr(self.cao, 'sleeps', cause)) for reason, cause in later]
        for reason, cause in cases:
            for before in (True, False):        # before the conductor is asked, and after its answer
                with self.subTest(reason, before=before):
                    self.fresh()
                    if not before:
                        self.answered()
                    cause()
                    self.waits(reason, *((get_or_start_clearing, 'DEV-8') if before else (clear_sessions,)))
                    self.assertEqual(self.cao.typed, [])
                    self.assertEqual(read_clearing_file(self.cfg).get('clearing', {}).get('state'),
                                     None if before else 'saved')
                    self.pause(False)
                    self.record('DEV-3', 'merged')

    def test_what_does_not(self):
        self.record('DEV-3', 'merged')
        self.record('DEV-4', 'abandoned')
        self.cao.all[LAST]['status'] = 'idle'
        for status in ('failed', 'delivered'):      # sent again by the same sender
            self.message(status)
        self.assertEqual(why_clearing_must_wait(self.cfg, self.cao), '')

    # The conductor's answer -----------------------------------------------------------
    def test_an_answer_that_nobody_waits_for(self):
        refused = 'REFUSED no clearing {} waits for an answer'
        self.assertEqual(self.run_command('saved', 'abcd1234'), refused.format('abcd1234'))
        row = get_or_start_clearing(self.cfg, self.cao, 'DEV-8')
        for command in (('saved', 'abcd1234'), ('not-saved', 'abcd1234', '--why', 'no')):
            self.assertEqual(self.run_command(*command), refused.format('abcd1234'))
        self.assertEqual(read_clearing_file(self.cfg)['clearing'], row)
        self.run_command('saved', row['id'])
        self.assertEqual(self.run_command('not-saved', row['id'], '--why', 'no'), refused.format(row['id']))
        self.assertEqual(read_clearing_file(self.cfg)['clearing']['state'], 'saved')

    def test_an_answer_that_it_could_not_be_saved(self):
        row = get_or_start_clearing(self.cfg, self.cao, 'DEV-8')
        self.assertEqual(self.run_command('not-saved', row['id'], '--why', 'the board is down'),
                         f"NOT_SAVED {row['id']}: nothing is cleared")
        self.waits('the conductor has not answered', clear_sessions)
        self.assertEqual(self.run_command('status'), f"CLEARING {row['id']} story=DEV-8 state=failed cleared=0/7 "
                         'role=conductor why=the board is down')
        self.assertEqual(self.cao.typed, [])

    def test_what_the_conductor_did_after_its_answer_is_not_lost(self):
        for last in ('Yes, I will do that in the next Story.', 'I wrote {}', '{} and then more', '{}\nThen more.'):
            for stopped in (False, True):       # also when the first command was not typed yet
                with self.subTest(last, stopped=stopped):
                    self.fresh()
                    answer = self.cao.all['conductor']['last'] = f'SAVED {self.answered()}'
                    if stopped:
                        self.cao.fail = (1, 'before', Killed())
                        self.assertRaises(Killed, clear_sessions, self.cfg, self.cao)
                    self.cao.all['conductor']['last'] = last.format(answer)
                    self.waits('it has to be asked again', clear_sessions)
                    self.assertEqual((self.cao.typed, read_clearing_file(self.cfg)), ([], {}))
                    self.assertNotIn(get_or_start_clearing(self.cfg, self.cao, 'DEV-8')['id'], answer)

    def test_what_comes_for_a_session_after_the_look_at_it(self):
        def works(role):
            self.cao.all[role]['turn'] = 3
        cases = [('conductor', ('inbox', LAST, 2)),     # while why_clearing_must_wait() looks at the others
                 ('conductor', ('last_message', 'conductor', 1)),
                 ('conductor', ('inbox', 'conductor', 3)),      # while it is looked at once more
                 ('reviewer', ('inbox', LAST, 2 * ROLE_ORDER.index('reviewer') + 2))]
        for role, moment in cases:
            for comes in (works, lambda role: self.message('pending', role=role)):
                with self.subTest(role=role, moment=moment, comes=comes):
                    self.fresh()
                    self.answered()
                    calls = []
                    def hook(name, seen):
                        calls.append((name, seen))
                        if (name, seen, calls.count((name, seen))) == moment:
                            comes(role)
                    self.cao.hook = hook
                    self.waits(f'{role} ', clear_sessions)
                    self.assertEqual(self.cao.cleared(), list(ROLE_ORDER[:ROLE_ORDER.index(role)]))

    # The clearing ---------------------------------------------------------------------
    def test_a_message_to_a_later_session_while_the_first_ones_are_cleared(self):
        self.answered()
        def arrives():
            if self.cao.cleared() == ['conductor'] and not self.cao.messages:
                self.message('pending')
        self.cao.sleeps = arrives
        self.waits(f'devloop-{LAST} did not get message 1 (pending)', clear_sessions)
        self.assertEqual(self.cao.cleared(), ['conductor'])
        self.cao.messages[0]['status'] = 'delivered'
        self.assertEqual(clear_sessions(self.cfg, self.cao)['state'], 'cleared')
        self.assertEqual(self.cao.cleared(), list(ROLE_ORDER))
        self.assertEqual(len(self.cao.typed), 2 * len(ROLE_ORDER))      # and each was asked once

    def test_a_program_that_stopped_goes_on_and_clears_no_session_twice(self):
        for number in range(1, 15):
            for when in ('before', 'after'):
                for error in (Killed(), TimeoutError(), CaoError(0, 'reset')):
                    with self.subTest(number=number, when=when, error=error):
                        self.fresh()
                        self.answered()
                        self.cao.fail = (number, when, error)
                        with self.assertRaises(type(error)):
                            clear_sessions(self.cfg, self.cao)
                        self.assertEqual(read_clearing_file(self.cfg)['clearing']['state'], 'clearing')
                        for _ in range(3):      # the session that was in the middle of it may still work
                            with contextlib.suppress(ClearingMustWait):
                                self.assertEqual(clear_sessions(self.cfg, self.cao)['state'], 'cleared')
                                break
                        self.assertEqual(read_clearing_file(self.cfg)['clearing']['state'], 'cleared')
                        self.assertEqual(self.cao.cleared(), list(ROLE_ORDER))

    def test_the_first_agent_that_fails_ends_it(self):
        def stuck(after):
            typed = self.cao.typed
            if typed and typed[-1][0] == 'reviewer' and typed[-1][1].startswith(after):
                self.cao.all['reviewer'].update(status='processing', turn=0)
        number = 2 * ROLE_ORDER.index('reviewer') + 1
        def refuses(call, *error):
            self.cao.fail = (call, 'before', CaoError(*error))
        no_role, no_sign = 'did not name its role within 120', 'no sign within 120 seconds that'
        for step, why, cause in (
                ('empty', no_role, lambda: self.cao.all['reviewer'].update(role='reviewer-hard')),
                ('empty', no_role, lambda: self.cao.all['reviewer'].update(role='reviewer_hard')),
                ('empty', no_role, lambda: self.cao.all['reviewer'].update(role='devloop-reviewer')),
                ('empty', no_role, lambda: self.cao.all['reviewer'].update(role='agent')),
                ('sending', no_sign, lambda: setattr(self.cao, 'sleeps', lambda: stuck('/clear'))),
                ('empty', no_role, lambda: setattr(self.cao, 'sleeps', lambda: stuck('This is'))),
                # A text stood in its input line, or CAO put its memory in front: the command was sent as a text.
                ('sending', no_sign, lambda: self.cao.all['reviewer'].update(typed='And ')),
                ('sending', 'CAO answered 409', lambda: refuses(number, 409, 'a text')),
                ('empty', 'CAO answered 500', lambda: refuses(number + 1, 500, 'a text'))):
            with self.subTest(why, step=step):
                self.fresh()
                self.answered()
                cause()
                row = clear_sessions(self.cfg, self.cao)
                self.assertEqual((row['state'], row['role'], row['sessions']['reviewer']['step'],
                                  row['cleared']), ('failed', 'reviewer', step, f'{number // 2}/7'))
                self.assertIn(why, row['why'])
                self.assertEqual(read_clearing_file(self.cfg)['clearing'], row)
                self.assertNotRegex(json.dumps(row), 'a text|cannot run')
                typed = {role for role, _ in self.cao.typed}
                self.assertEqual(typed & set(ROLE_ORDER[ROLE_ORDER.index('reviewer') + 1:]), set())
                self.waits('the conductor has not answered', clear_sessions)

    def test_the_answer_as_the_programs_may_show_it(self):
        for form, known in (('{}', True), ('`{}`', True), ('● {}.\n\n  a hint', True), ('not {}', False),
                            ('{}-hard', False)):
            self.fresh()
            self.answered()
            shown = self.cao.last_message
            self.cao.last_message = lambda terminal: form.format(shown(terminal)) if self.cao.typed else shown(terminal)
            self.assertEqual(clear_sessions(self.cfg, self.cao)['state'], 'cleared' if known else 'failed', form)

    # Notes, the mark, the file --------------------------------------------------------
    def test_notes(self):
        self.assertEqual(self.run_command('notes'), 'NO_NOTES')
        path = os.path.join(self.cfg['state_dir'], 'notes.md')
        with mock.patch('os.fchmod'):      # it is never open to others, also not for a moment
            self.assertEqual(self.run_command('note', 'Write to me in Korean.\nAlways.'), 'NOTED')
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        os.chmod(path, 0o644)
        self.run_command('note', 'No Story on a Friday.')
        self.assertEqual([line.split(' ', 2)[2] for line in self.run_command('notes').splitlines()],
                         ['Write to me in Korean. Always.', 'No Story on a Friday.'])
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        clearing_id = get_or_start_clearing(self.cfg, self.cao, 'DEV-8')['id']
        for command in (('note', 'A third one.'), ('saved', clearing_id, '--notes'), ('skip', '--by', 'dana'),
                        ('status',)):
            self.assertNotRegex(self.run_command(*command), 'Korean|Friday|third')

    def test_do_not_clear_now_holds_for_one_story(self):
        self.assertEqual(self.run_command('status'), 'NO_CLEARING')
        self.assertIsNone(use_up_skip_mark(self.cfg, 'DEV-8'))
        clearing_id = self.answered()
        self.assertIsNone(use_up_skip_mark(self.cfg, 'DEV-8'))
        self.assertEqual(read_clearing_file(self.cfg)['clearing']['id'], clearing_id)
        skip, row = self.run_command('skip', '--by', 'dana').splitlines()
        self.assertRegex(skip, r'^SKIP by=dana at=\d{4}-\S+Z: the sessions are not cleared before the next Story$')
        self.assertEqual(row, f'CLEARING {clearing_id} story=DEV-8 state=saved cleared=0/7')
        self.assertEqual(use_up_skip_mark(self.cfg, 'DEV-8')['by'], 'dana')
        self.assertIsNone(use_up_skip_mark(self.cfg, 'DEV-8'))
        self.assertEqual(self.run_command('status'), 'CLEARING - story=DEV-8 state=skipped cleared=0/7')

    def test_the_file_is_changed_under_a_lock(self):
        with change_clearing_file(self.cfg), open(os.path.join(self.cfg['state_dir'], '.clearing.lock')) as other:
            with self.assertRaises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_what_cao_is_asked(self):
        cao = RealCao({'cao': {'api': 'http://cao.example'}, 'kit': self.cfg['kit']})
        with mock.patch.object(cao, '_call', return_value={'output': 'x'}) as call:
            cao.type_in('t1', '/clear')
            self.assertEqual(cao.last_message('t1'), 'x')
        self.assertEqual([c.args[:3] for c in call.call_args_list], [
            ('POST', '/terminals/t1/input', {'message': '/clear', 'refuse_if_waiting': 'true'}),
            ('GET', '/terminals/t1/output', {'mode': 'last'})])


class BeforeAStoryTest(Seven, BoardCase):
    """The passes of the receiver, with the real clearing."""
    take_next_clearing_step = staticmethod(take_next_clearing_step)
    words = 'The words of the conductor'

    def answer(self, *command):
        """The conductor reads its messages and answers the question."""
        for message in self.cao.messages:
            message['status'] = 'delivered'
        row = read_clearing_file(self.cfg)['clearing']
        self.run_command(*(('saved', row['id']) if not command else (*command, row['id'], '--why', self.words)))
        self.cao.all['conductor']['last'] = f"SAVED {row['id']}"

    def sent(self):
        """The first lines of all messages, without the ids."""
        return [m['message'].splitlines()[0].partition('=')[0::2][m['message'].startswith('DEVLOOP DISPATCH')]
                for m in reversed(self.cao.messages)]

    def test_no_two_heartbeats_of_a_clearing_are_further_apart_than_the_longest_step(self):
        """Each request to CAO takes as long as it may, and the last session never says its role."""
        seconds, heartbeats = [0], []

        def takes(duration):
            seconds[0] += duration

        def slow(ask):
            return lambda *args, **how: takes(CAO_REQUEST_TIMEOUT_SECONDS) or ask(*args, **how)
        self.look()
        self.answer()
        self.cao.all[LAST]['role'] = 'agent'
        for name in ('inbox', 'terminal', 'type_in', 'last_message'):
            setattr(self.cao, name, slow(getattr(self.cao, name)))
        with mock.patch('time.sleep', takes), \
                mock.patch('services.paca_receiver.clearing_before_story.write_heartbeat',
                           lambda store: heartbeats.append(seconds[0])):
            self.look()
        clearing = read_clearing_file(self.cfg)['clearing']
        self.assertEqual((clearing['state'], clearing['cleared']), ('failed', '6/7'))
        ends = [*heartbeats, seconds[0]]
        self.assertLessEqual(max(end - begin for begin, end in zip(heartbeats, ends[1:])), PACA_RECEIVER.longest_step)

    def goes_on(self, waits):
        with mock.patch('services.paca_receiver.clearing_before_story.Cao', lambda cfg: self.cao):
            return clearing_can_go_on(self.cfg, waits)

    def log(self):
        with open(self.store.path('log.md')) as fh:
            return re.sub('^.* UTC ', '', fh.read(), flags=re.MULTILINE)

    def test_the_sessions_are_cleared_and_then_the_story_goes(self):
        self.assertEqual((self.look(), self.look()), ('answer', 'answer'))
        [message], number = self.cao.messages, read_clearing_file(self.cfg)['clearing']['id']
        self.assertRegex(message['message'], rf'^DEVLOOP SAVE clearing={number}\nclaim=[0-9a-f]{{8}}\n')
        for part in ('draft Story in Refinement without an assignee', 'KIT/bin/devloop clearing note TEXT',
                     f'\nSAVED {number}\n', f'KIT/bin/devloop clearing saved {number}, with --stories',
                     f'KIT/bin/devloop clearing not-saved {number} --why TEXT'):
            self.assertIn(part, message['message'])
        self.assertFalse(self.goes_on('answer'))
        self.answer()
        self.assertTrue(self.goes_on('answer'))
        self.assertEqual((self.look(), self.sent()), ('safe', ['DEVLOOP SAVE clearing']))
        self.assertEqual((self.goes_on('safe'), self.look(), self.sent()[1:]), (True, None, ['DEV-8']))
        steps = [rf'clearing {number}: {role} cleared at \S+Z\n' for role in ROLE_ORDER]
        self.assertRegex(self.log(), f"{''.join(steps)}clearing {number}: cleared 7/7\n")
        self.told()
        self.answer()                                   # no clearing waits for one, but the message is read
        self.record('DEV-8', 'merged', uid(108))
        self.stories(9)
        self.assertEqual((self.look(), self.sent()[2:]), ('answer', ['DEVLOOP SAVE clearing']))

    def test_a_stop_at_any_write_loses_and_repeats_nothing(self):
        real = os.replace
        for after in (False, True):
            left = [0]
            for number in itertools.count(1):
                def replace(*names):
                    left[0] -= 1
                    if left[0] or after:
                        real(*names)
                    if not left[0]:
                        raise Killed
                self.fresh()
                Claims(self.cfg).drop('DEV-8')
                left, waits = [number], 'nothing yet'
                while waits:
                    with contextlib.suppress(Killed), mock.patch.object(os, 'replace', replace):
                        waits = self.look()
                    if read_clearing_file(self.cfg).get('clearing', {}).get('state') == 'asked' and waits == 'answer':
                        self.answer()
                self.look()
                self.assertEqual((self.cao.cleared(), self.sent()),
                                 (list(ROLE_ORDER), ['DEVLOOP SAVE clearing', 'DEV-8']), (after, number))
                if left[0] > 0:
                    break
            self.assertGreater(number, 30)

    def test_a_message_that_cao_did_not_take(self):
        self.cao.before = TimeoutError()
        self.look()
        self.cao.before = None
        self.stories()
        self.assertEqual((self.look(), self.sent()), (None, []))        # no Story needs it any more
        self.stories(8)
        self.cao.after = TimeoutError()                 # it has the message, but its answer is lost
        self.assertEqual((self.look(), self.look(), self.sent()), (None, 'answer', ['DEVLOOP SAVE clearing']))
        self.cao.after = None
        self.answer()
        self.look()
        self.cao_restarts()
        self.assertEqual((self.sent()[1:], len(self.cao.cleared())), (['DEV-8'], 7))

    def cao_restarts(self):
        """The Story's message gets no answer, and at the next pass the conductor does not run yet."""
        self.cao.before = TimeoutError()
        self.look()
        self.cao.before, self.cao.terminals = None, []
        self.look()
        self.cao.terminals = ['t0']
        self.look()

    def test_a_moment_that_is_not_safe(self):
        self.cao.all[LAST]['status'] = 'processing'
        self.assertEqual((self.look(), self.goes_on('safe'), self.sent()), ('safe', False, []))
        self.assertIn(f'DEV-8 waits: devloop-{LAST} is processing\n', self.log())
        self.cao.all[LAST]['status'] = 'idle'
        self.assertTrue(self.goes_on('safe'))
        self.look()
        self.answer()
        self.pause(True)
        self.assertEqual((self.look(), self.cao.typed), (None, []))
        self.cao.down = CaoError(0, 'down')
        self.pause(False)
        self.assertTrue(self.goes_on('safe'))           # the pass finds that too, and counts it
        self.told()

    def test_what_failed_is_told_once_and_the_mark_lets_the_story_go(self):
        why = {'conductor': self.words, 'reviewer': 'did not name its role within 120 seconds'}
        for role, count in (('conductor', 0), ('reviewer', ROLE_ORDER.index('reviewer'))):
            self.fresh()
            Claims(self.cfg).drop('DEV-8')
            self.look()
            self.cao.all['reviewer']['role'] = self.words
            self.answer(*['not-saved'] * (role == 'conductor'))
            self.assertTrue(self.goes_on('answer'))
            self.assertEqual((self.look(), self.look(), self.goes_on('mark')), ('mark', 'mark', False))
            self.told(f'{count}/7 sessions were cleared before DEV-8. It stopped at devloop-{role}: {why[role]}. ')
            self.cao.terminals = []
            self.look()
            self.cao.terminals = ['t0']
            self.look()
            self.told('the conductor is not running')
            self.assertEqual((len(self.sent()), len(self.cao.cleared())), (1, count and count + 1))
            self.run_command('skip', '--by', 'dana')
            self.assertEqual((self.goes_on('mark'), self.look(), self.sent()[1:]), (True, None, ['DEV-8']))
        self.assertIn(f': failed {count}/7, reviewer: {why[role]}\n', self.log())
        self.assertNotIn(self.words, self.log())

    def test_a_wait_without_end_is_told_once(self):
        def another_last_line():
            self.cao.all['conductor']['last'] = 'Saved.'
        for comes, why in ((another_last_line, 'the conductor did something after its answer'),
                           (lambda: self.message('failed'), f'devloop-{LAST} did not get message'),
                           (lambda: None, 'the conductor has not answered clearing')):
            self.look()
            for minutes, told in ((14, ()), (16, (f'Z. Now: {why}',)), (30, ())):
                if 'answered' not in why:
                    self.answer()
                comes()
                with mock.patch('services.paca_receiver.follow_up_claim.utcnow',
                                lambda: utcnow() + timedelta(minutes=minutes)), \
                        mock.patch('services.paca_receiver.clearing_before_story.now', lambda: 'not again'):
                    self.look()
                    self.look()
                self.told(*told)
            self.stories()
            self.look()
            self.assertEqual(self.store.read('waits.json', None), {})
            self.stories(8)
            self.cao.messages.clear()

    def test_a_failed_clearing_is_told_again_only_while_its_own_story_waits(self):
        failed, waits = 'sessions were cleared before DEV-8', 'DEV-9 still waits for the clearing of the sessions'
        for first_passes, later_passes in (
                (((0, (failed,)), (59, ()), (61, (failed,))), ((122, (waits,)), (183, (waits,)))),
                ((), ((0, (failed,)), (61, (waits,)), (122, (waits,))))):       # DEV-9 comes before this is told
            self.fresh()
            self.stories(8)
            self.look()
            self.answer('not-saved')
            for minutes, told in first_passes:
                self.assertEqual(self.look_later(minutes), 'mark')
                self.told(*told)
            self.cao.all[LAST]['status'] = 'processing'     # so no clearing for DEV-9 takes the place of the failed one
            self.stories(9)
            for minutes, told in later_passes:
                self.assertEqual(self.look_later(minutes), 'safe')
                self.told(*told)
            self.stories()
            self.look()

    def test_old_profiles_are_told_again_while_they_are_old(self):
        self.cfg.files['workplace.local.toml'] = {'team': {'name': 'old'}}
        for minutes, told in ((0, ('the profiles are old',)), (59, ()), (61, ('the profiles are old',))):
            self.assertEqual(self.look_later(minutes), 'install')
            self.told(*told)
        self.cfg.files['workplace.local.toml'] = {}
        self.assertEqual(self.look_later(200), 'answer')
        self.assertEqual([alert for alert in self.alerts if 'profiles' in alert], [])

    def old_profile_stops_it(self):
        """Until it is installed anew, and the team runs with it, no step is taken, and the user is told once."""
        def progress():
            return read_clearing_file(self.cfg), list(self.cao.typed), self.sent()
        before, profile = progress(), Path(self.cfg['state_dir'], 'agent-store', f'devloop-{LAST}.md')
        profile.parent.mkdir(exist_ok=True)
        other_names = ('the team runs with other profiles than the settings name: close its session in CAO, then run '
                       'bin/devloop team install and bin/devloop team up')
        for problem, name, name_in_file, text in (
                (other_names, 'devloop', 'old', ''),        # changed while the receiver runs, which keeps its own
                (f'the installed profile of devloop-{LAST} names docs/gone.md, which is not in the kit: '
                 'run bin/devloop team install', 'devloop', 'devloop', 'Read `KIT/docs/gone.md` now.'),
                (other_names, 'old', 'old', '')):
            profile.write_text(text)
            self.cfg['team']['name'] = name
            self.cfg.files['workplace.local.toml'] = {'team': {'name': name_in_file}}
            for terminals, waits in ((['t0'], 'install'), ([], None), (['t0'], 'install')):
                self.cao.terminals = terminals
                self.assertEqual((self.look(), self.goes_on('install'), progress()), (waits, False, before))
            self.told(f'DEV-8 waits, and no session is cleared: {problem}.', 'the conductor is not running')
            self.assertIn(f'DEV-8 waits: {problem}\n', self.log())
        self.cfg['team']['name'] = 'devloop'
        self.cfg.files['workplace.local.toml'] = {}
        team, old_role = read_team(self.cfg), f'(role `devloop-{LAST}`). Read `KIT/docs/gone.md` now.'
        all_seven = team['terminals_with_new_roles']
        for text, with_new_roles in ((old_role, all_seven), (old_role, all_seven[:-1]),
                                     (f'(role `{LAST}`)', all_seven[:-1])):     # installed anew, and the agent runs on
            profile.write_text(text)
            self.team(team['roles'], with_new_roles)
            self.assertEqual((self.look(), self.goes_on('install'), progress()), ('install', False, before))
        self.told("DEV-8 waits, and no session is cleared: the team's profiles are from before the roles changed: "
                  'close its session in CAO, then run bin/devloop team install and bin/devloop team up.')
        self.team(team['roles'], all_seven)
        profile.write_text(f'(role `{LAST}`). Read `KIT/team.json` now.')
        self.assertTrue(self.goes_on('install'))

    def test_an_old_profile_stops_each_step(self):
        for step in ((), (self.look,), (self.look, self.answer), (self.look,)):
            for do in step:
                do()
            self.old_profile_stops_it()     # before the question, the answer, the clearing and the Story
        self.assertEqual((self.look(), self.sent(), self.cao.cleared()),
                         (None, ['DEVLOOP SAVE clearing', 'DEV-8'], list(ROLE_ORDER)))
        self.told()
        self.fresh()
        Claims(self.cfg).drop('DEV-8')
        self.run_command('skip', '--by', 'dana')
        self.old_profile_stops_it()
        self.assertEqual((self.look(), self.sent(), self.cao.typed), (None, ['DEV-8'], []))

    def test_an_old_agent_stops_a_pass_at_each_moment_in_which_team_status_writes_the_record(self):
        team, looks, self.cfg['cao'] = read_team(self.cfg), [], {'session': 'devloop'}
        for role in ROLE_ORDER:
            self.cfg['team'][role] = {'provider': 'codex', 'model': 'm', 'label': 'l'}
        self.cao.session_terminals = lambda name: [{'id': agent['id'], 'agent_profile': agent['profile']}
                                                   for agent in team['roles'].values()]
        self.team(team['roles'], team['terminals_with_new_roles'][:-1])
        self.run_command('skip', '--by', 'dana')

        def before_each_line(frame, event, arg):        # Python does not call it for what it does itself
            if frame.f_code.co_name in ('write_team', 'write_in_one_step'):
                looks.append((self.look(), 'skip' in read_clearing_file(self.cfg)))
                return before_each_line
        self.addCleanup(sys.settrace, sys.gettrace())
        found_just_before = mock.patch('services.paca_receiver.handover.find_conductor_terminal', return_value='t0')
        with mock.patch('commands.team.Cao', lambda cfg: self.cao), contextlib.redirect_stdout(io.StringIO()), \
                found_just_before:
            sys.settrace(before_each_line)
            do_status(self.cfg)
            sys.settrace(None)
        self.assertEqual((set(looks), self.sent()), ({('install', True)}, []))
        self.told('the profiles are old')
        with mock.patch('shared.team.record.read_team', side_effect=[team]):        # and it is read once
            self.assertFalse(has_agent_with_old_role(self.cfg))

    def test_the_mark_holds_for_one_story(self):
        self.cao.before = TimeoutError()                # the question does not go out, and is not needed any more
        self.look()
        self.run_command('skip', '--by', 'dana')
        self.cao_restarts()
        self.assertNotIn('skip', read_clearing_file(self.cfg))
        self.assertEqual((self.sent(), self.cao.typed), (['DEV-8'], []))
        self.assertRegex(self.log(), r'DEV-8 goes without a clearing: the mark of dana, set at \S+Z\n')

    def test_the_story_that_comes_next_can_change(self):
        self.look()
        self.answer('not-saved')
        self.stories(9)
        self.assertEqual(self.look(), 'answer')
        self.told(f'0/7 sessions were cleared before DEV-8. It stopped at devloop-conductor: {self.words}. ')
        self.assertEqual(self.store.read('waits.json', {})['story'], 'DEV-9')
        self.answer()
        first = read_clearing_file(self.cfg)['clearing']['id']
        self.stories(10)
        self.look()                                     # the same clearing goes on for DEV-10
        self.assertEqual((read_clearing_file(self.cfg)['clearing']['id'], len(self.cao.cleared())), (first, 7))
        self.stories(11)                                # it was for DEV-10
        self.assertEqual((self.look(), len(self.sent())), ('answer', 3))
        self.stories()
        self.assertEqual((self.look(), read_clearing_file(self.cfg)), (None, {}))


class FromChatTest(Seven, StoryCase):
    """A Story that a person starts in chat: the conductor has put it on the board, and commands/story.py keeps the
    rule."""
    take_next_clearing_step = staticmethod(take_next_clearing_step)

    def test_it_is_opened_only_after_the_clearing_or_with_the_mark(self):
        self.gh, self.cfg['paca_receiver'] = GitHub(), settings(self.dir, port=9890)['paca_receiver']
        for mark in (False, True):
            self.fresh()
            self.move(S, 'Todo')
            self.assertIn('NOT_HANDED_OVER', self.open(code=1))
            self.look()
            self.assertIn('NOT_HANDED_OVER', self.open(code=1))     # so no record comes while a clearing runs
            self.assertEqual((read_clearing_file(self.cfg)['clearing']['state'], self.claims()[1:]), ('asked', []))
            if mark:
                self.run_command('skip', '--by', 'dana')
            else:
                self.cao.messages[0]['status'] = 'delivered'
                number = read_clearing_file(self.cfg)['clearing']['id']
                self.cao.all['conductor']['last'] = self.run_command('saved', number)[-14:]
                self.look()
            self.look()
            self.open()
            self.look()
            self.assertEqual((len(self.cao.cleared()), read_clearing_file(self.cfg)), (0 if mark else 7, {}))
            os.remove(os.path.join(self.cfg['state_dir'], 'stories', f'{S}.json'))
            os.remove(Claims(self.cfg).path)

    def test_a_clearing_that_is_half_way_ends_with_the_next_record(self):
        self.gh, self.cfg['paca_receiver'] = GitHub(), settings(self.dir, port=9890)['paca_receiver']
        self.look()
        number = read_clearing_file(self.cfg)['clearing']['id']
        self.cao.messages[0]['status'] = 'delivered'
        self.cao.all['conductor']['last'] = self.run_command('saved', number)[-14:]
        self.cao.fail = (5, 'before', CaoError(0, 'down'))
        self.look()
        self.open(code=1)
        row = read_clearing_file(self.cfg)['clearing']
        self.assertEqual((row['id'], row['state'], row['cleared']), (number, 'clearing', '2/7'))
        self.run_command('skip', '--by', 'dana')
        self.cfg['paca']['enabled'] = False                 # a whole Story without the board, and without a pass
        for command in (('open', '--summary', 'x', '--branch', 'b', '--base-sha', sha(1)),
                        ('block', '--reason', 'HUMAN_DECISION', '--note', 'n'), ('close', '--result', 'abandoned')):
            self.run_cli(command[0], '--story', 'APPAI-500', *command[1:])
        self.assertEqual(list(read_clearing_file(self.cfg)), ['skip'])    # the mark is for the next Story still
        with change_clearing_file(self.cfg) as data:
            del data['skip']
        self.cfg['paca']['enabled'] = True
        self.assertEqual((self.look(), read_clearing_file(self.cfg)['clearing']['cleared']), ('answer', '0/7'))
        self.assertNotEqual(read_clearing_file(self.cfg)['clearing']['id'], number)


class ShippedProfilesTest(Seven, StoryCase):
    """A team as `devloop team up` starts it, with the names that the settings and the profiles have."""
    take_next_clearing_step = staticmethod(take_next_clearing_step)

    def start(self, profile):
        """CAO starts an agent, which knows of its role what its profile says."""
        text = Path(installed_profile(profile)).read_text()
        role = profile.removeprefix('devloop-')
        self.cao.all[role]['role'] = re.search(r'([\w-]+)\W+of a fixed seven-agent team', text)[1]
        self.windows.append({'id': self.cao.all[role]['id'], 'agent_profile': profile})
        return self.windows[-1]

    def st(self, *args, **more):
        out = super().st(*args, **more)
        self.sent_to.update(re.findall(r' to=(\S+)', out))
        return out

    def test_the_team_starts_and_does_a_whole_story(self):
        self.gh, self.cfg['paca_receiver'] = GitHub(), settings(self.dir, port=9890)['paca_receiver']
        self.cfg['team'], self.windows, self.sent_to = load(ROOT)['team'], [], set()
        for folder in ('agents', 'bin', 'commands', 'docs'):        # the files that a profile names
            os.symlink(os.path.join(ROOT, folder), os.path.join(self.cfg['kit'], folder))
        os.makedirs(os.path.dirname(installed_profile('x')))
        for role in ROLE_ORDER:
            spec = self.cfg['team'][role]
            spec['workdir'] = self.dir
            text = render(self.cfg, template_path(self.cfg, role), role)
            Path(installed_profile(f'devloop-{role}')).write_text(text)
        self.cao.session_terminals = lambda name: self.windows
        self.cao.patch = mock.Mock()
        self.cao.post = lambda path, params, timeout: self.start(params['agent_profile'])

        def launch(command, **how):
            self.start(command[command.index('--agents') + 1])
            return mock.Mock(returncode=0)
        self.move(S, 'Todo')
        with mock.patch('commands.team.Cao', lambda cfg: self.cao), mock.patch('subprocess.run', launch), \
                contextlib.redirect_stdout(io.StringIO()):
            do_up(self.cfg, False)
            self.cao.all[LAST]['role'] = f'devloop-{LAST}'      # as if an older kit had started this one
            record = read_team(self.cfg)
            self.team(record['roles'], record['terminals_with_new_roles'][:-1])
            self.assertEqual((self.look(), self.cao.messages, self.cao.typed), ('install', [], []))
            self.windows.clear()
            do_up(self.cfg, False)
        team = read_team(self.cfg)['roles']
        self.assertEqual([team[role]['id'] for role in ROLE_ORDER], [s['id'] for s in self.cao.all.values()])

        self.look()
        self.cao.messages[0]['status'] = 'delivered'
        number = read_clearing_file(self.cfg)['clearing']['id']
        self.cao.all['conductor']['last'] = self.run_command('saved', number)[-14:]
        self.look()
        self.look()
        self.assertEqual((self.cao.cleared(), self.handed()), (list(ROLE_ORDER), ['', S]))
        self.assertEqual({message['receiver'] for message in self.cao.messages}, {team['conductor']['id']})

        self.open()
        for key in ('APPAI-457', 'APPAI-458'):
            self.add(key)
        self.st('sync')
        self.st('planned')
        self.do_task('APPAI-457', 10)
        self.do_task('APPAI-458', 11, lane='hard')
        self.st('sync')
        self.st('pr', '--number', '7', '--head', sha(20))
        self.to_gate()
        self.merged = True
        self.st('merged')
        self.st('result', '--tests', 'all pass')
        for step in ('field', 'comment'):
            self.st('reported', '--step', step)
        self.st('close', '--result', 'merged')
        self.assertEqual((self.next(), self.status()), ('CLOSED merged', 'Done'))
        self.assertEqual(self.sent_to, set(team) - {'conductor'})


if __name__ == '__main__':
    unittest.main()
