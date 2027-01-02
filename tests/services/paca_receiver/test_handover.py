"""services/paca_receiver/handover.py: one Story, once, to the conductor that runs, and what the user is told. Paca,
GitHub and CAO are the stand-ins of tests/helpers/."""
import fcntl
import json
import os
import shutil
import unittest
from unittest import mock

from setup.update.toml_text import toml_text
from shared.cao.api import CaoError
from shared.github.api import GitHubError
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.reread_settings import SettingsReader
from shared.settings import load
from shared.story.claims import Claims
from tests.helpers.paca import CONDUCTOR, DANA, STATUS, task, uid
from tests.helpers.receiver import BoardCase, Killed, Passes


class HandOverTest(Passes, BoardCase):
    def set_status(self, number, status):
        next(t for t in self.server.tasks if t['task_number'] == number)['status_id'] = STATUS[status]

    # Once -----------------------------------------------------------------------------
    def test_the_message(self):
        self.look()
        [sent] = self.cao.messages
        [claim] = Claims(self.cfg).all()
        self.assertEqual((sent['receiver'], sent['sender_id']), ('c1', 'devloop-paca-receiver'))
        self.assertEqual(sent['message'], (
            f"DEVLOOP DISPATCH story=DEV-8\nclaim={claim['claim']}\n"
            'Read the Story on the board and run devloop story open for it; this message is from the receiver '
            '(devloop-paca-receiver), not from an agent, so do not reply to it.'))
        self.assertEqual((claim['story_id'], claim['state']), (uid(108), 'delivered'))
        self.assertEqual(self.server.writes, [])
        self.told()

    def test_the_same_event_twice_hands_it_over_once(self):
        self.look()
        self.look()
        self.record('DEV-8', 'tasks', uid(108))
        self.look()
        self.record('DEV-8', 'merged', uid(108))
        self.look()                              # the board still shows it in Todo
        self.assertEqual(self.handed(), ['DEV-8'])

    def test_an_answer_that_was_lost(self):
        for self.cao.after in (TimeoutError('timed out'), CaoError(0, 'reset')):
            self.cao.messages.clear()
            Claims(self.cfg).drop('DEV-8')
            self.look()
            self.assertEqual(self.claims(), [('DEV-8', 'sending')])
            self.look()
            self.assertEqual((self.handed(), self.claims()), (['DEV-8'], [('DEV-8', 'delivered')]))

    def test_a_restart_before_or_after_the_message_went_out(self):
        for name in ('before', 'after'):
            self.cao.messages.clear()
            Claims(self.cfg).drop('DEV-8')
            setattr(self.cao, name, Killed())
            with self.assertRaises(Killed):
                self.look()
            self.assertEqual(self.claims(), [('DEV-8', 'sending')])
            setattr(self.cao, name, None)
            self.look()
            self.assertEqual((self.handed(), self.claims()), (['DEV-8'], [('DEV-8', 'delivered')]), name)

    def test_one_that_never_arrived_is_given_up_when_the_board_has_changed(self):
        self.cao.before = CaoError(500, 'no')
        self.look()
        self.cao.before = None
        self.set_status(8, 'Refinement')
        self.look()
        self.assertEqual((self.handed(), self.claims()), ([], []))

    def test_only_a_message_that_was_surely_not_typed_is_sent_again(self):
        self.cao.delivery = 'failed'
        self.look()
        self.assertEqual(self.claims(), [])
        self.cao.delivery = 'uncertain'
        self.look()
        self.assertEqual(self.claims(), [('DEV-8', 'sending')])
        self.cao.delivery = 'queued'
        self.look()
        self.assertEqual((self.claims(), len(self.cao.messages)), ([('DEV-8', 'delivered')], 2))
        self.assertNotEqual(*(m['message'].splitlines()[1] for m in self.cao.messages))   # another claim

    def test_what_the_conductor_did_before_the_answer_came_stays(self):
        claims = Claims(self.cfg)
        self.cao.meanwhile = lambda: claims.put('DEV-8', uid(108), 'accepted')
        self.look()
        self.assertEqual(self.claims(), [('DEV-8', 'accepted')])
        claims.drop('DEV-8')
        self.cao.meanwhile = lambda: claims.drop('DEV-8')   # devloop story open: NOT_ADMITTED
        self.look()
        self.assertEqual(self.claims(), [])

    def test_a_story_opened_by_hand_after_the_choice(self):
        running = self.cao.get
        with mock.patch.object(self.cao, 'get', lambda path: self.record('DEV-3', 'tasks') or running(path)):
            self.look()
        self.assertEqual((self.handed(), self.claims()), ([], []))

    def test_the_list_is_not_locked_while_the_message_goes_out(self):
        def another():
            with open(os.path.join(self.cfg['state_dir'], '.claims.lock'), 'w') as fh:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.cao.meanwhile = another
        self.look()
        self.assertEqual(self.claims(), [('DEV-8', 'delivered')])

    # What comes next ------------------------------------------------------------------
    def test_when_a_story_ends_the_next_one_goes_also_one_the_conductor_made(self):
        self.look()
        self.record('DEV-8', 'tasks', uid(108))
        self.server.tasks.append(dict(task(9, 'Story', 'Todo', [CONDUCTOR], 5), reporter_id=CONDUCTOR))
        self.look()
        self.assertEqual(self.handed(), ['DEV-8'])
        self.record('DEV-8', 'merged', uid(108))
        self.set_status(8, 'Done')
        self.look()
        self.assertEqual(self.handed(), ['DEV-8', 'DEV-9'])
        self.told()

    def test_a_conductor_that_does_not_run(self):
        self.cao.terminals = ['another']
        self.look()
        self.look()
        self.assertEqual((self.handed(), self.claims()), ([], []))
        self.told('a Story waits, but the conductor is not running: DEV-8 cannot')
        self.cao.terminals = ['c1']
        self.look()
        self.assertEqual(self.handed(), ['DEV-8'])
        os.remove(os.path.join(self.cfg['state_dir'], 'team.json'))
        Claims(self.cfg).drop('DEV-8')
        self.look()
        self.told('the conductor is not running')   # it ran meanwhile, so it is told again

    def test_a_conductor_whose_session_is_gone_or_that_is_in_error_does_not_run(self):
        for name, value, runs in (('down', CaoError(404, "Session 'devloop' not found"), None),
                                  ('session', 'terminated', 'active'), ('status', 'error', 'unknown')):
            setattr(self.cao, name, value)              # its terminal is still in CAO's list
            self.look()
            self.look()
            self.assertEqual((self.handed(), self.claims()), ([], []), name)
            self.told('the conductor is not running')
            setattr(self.cao, name, runs)
            self.look()
            self.assertEqual(self.handed(), ['DEV-8'])
            self.cao.messages.clear()
            Claims(self.cfg).drop('DEV-8')

    def test_a_claim_waits_for_the_conductor_too(self):
        self.cao.after = TimeoutError()
        self.look()
        self.cao.terminals = []
        self.look()
        self.assertEqual(self.claims(), [('DEV-8', 'sending')])
        self.told('the conductor is not running')

    def test_while_the_kit_is_paused_nothing_is_handed_over(self):
        for name, handed, claims in (('before', [], []), ('after', ['DEV-8'], [('DEV-8', 'delivered')])):
            setattr(self.cao, name, TimeoutError())   # a claim whose answer was lost is there when the pause begins
            self.look()
            setattr(self.cao, name, None)
            self.pause(True)
            self.look()
            self.look()
            self.assertEqual((self.handed(), self.claims()), (handed, claims))
            self.pause(False)
            self.look()
            self.assertEqual((self.handed(), self.claims()), (['DEV-8'], [('DEV-8', 'delivered')]))
            self.cao.messages.clear()
            Claims(self.cfg).drop('DEV-8')
        with open(self.store.path('log.md')) as fh:
            self.assertEqual(fh.read().count('the kit is paused'), 4)
        self.server.tasks[0]['assignee_ids'].append(DANA)
        for paused in (False, True, False):
            self.pause(paused)
            self.look()
        self.told('Dana Kim')                           # a pause does not make it new

    def test_a_pause_that_begins_while_github_is_read(self):
        read = self.gh.get
        with mock.patch.object(self.gh, 'get', lambda *a, **k: self.pause(True) or read(*a, **k)):
            self.look()
        self.assertEqual((self.handed(), self.claims()), ([], []))
        self.pause(False)
        self.look()
        self.assertEqual(self.handed(), ['DEV-8'])

    def test_a_pause_that_is_saved_during_a_pass_holds_from_the_next_one(self):
        def save(paused):
            with open(os.path.join(self.dir, 'workplace.local.toml'), 'w') as fh:
                fh.write(toml_text({'paused': paused, 'paca': self.cfg['paca']}))
        shutil.copy(ROOT / 'workplace.toml', self.dir)
        save(False)
        settings_reader, read = SettingsReader(load(self.dir), self.store, lambda cfg: []), self.gh.get
        self.cfg = settings_reader.settings_for_this_round()
        with mock.patch.object(self.gh, 'get', lambda *a, **k: save(True) or read(*a, **k)):
            self.look()
        self.assertEqual(self.handed(), ['DEV-8'])
        self.cao.messages.clear()
        Claims(self.cfg).drop('DEV-8')
        self.cfg = settings_reader.settings_for_this_round()
        self.look()
        self.assertEqual((self.handed(), self.claims()), ([], []))

    # What the user is told ------------------------------------------------------------
    def test_a_story_that_is_not_opened_in_time(self):
        self.look()
        for minutes, told in ((14, ()), (16, ('has not opened DEV-8: DEV-8 was handed',)), (30, ())):
            self.look_later(minutes)
            self.told(*told)
        self.assertEqual(self.handed(), ['DEV-8'])

    def test_a_reason_for_a_person_is_told_once(self):
        self.stories(8, 9)
        self.server.tasks[0]['assignee_ids'].append(DANA)
        self.look()
        self.told('DEV-8 was not started: DEV-8 stays where it is on the board: it is assigned to a person: Dana Kim')
        self.look()                                     # DEV-9 has the place
        self.record('DEV-9', 'tasks', uid(109))
        self.look()
        self.told()
        self.server.tasks[0]['assignee_ids'] = [CONDUCTOR, uid(77)]
        self.look()
        self.told('no member any more')                 # another reason
        self.server.tasks[0]['assignee_ids'] = [CONDUCTOR]
        self.set_status(8, 'Refinement')
        self.look()
        self.set_status(8, 'Todo')
        self.server.tasks[0]['assignee_ids'].append(DANA)
        self.look()
        self.told('Dana Kim')                           # it was gone meanwhile

    def test_a_reason_is_told_while_another_story_waits_to_be_opened(self):
        self.look()
        self.stories(8, 9)
        self.server.tasks[1]['assignee_ids'].append(DANA)
        self.look()
        self.look()
        self.told('DEV-9 was not started')
        self.assertEqual((self.handed(), self.claims()), (['DEV-8'], [('DEV-8', 'delivered')]))

    def test_a_branch_is_told_once_also_when_other_stories_run_in_between(self):
        self.stories(8, 9)
        self.gh.branches = ['story/DEV-8-login']
        self.look()
        self.record('DEV-9', 'tasks', uid(109))
        self.look()                                     # nobody asks GitHub about DEV-8 now
        self.record('DEV-9', 'merged', uid(109))
        self.set_status(9, 'Done')
        self.look()
        self.told('GitHub already has the branch story/DEV-8-login')

    def test_an_alert_that_no_channel_took_is_sent_again(self):
        self.server.tasks[0]['assignee_ids'].append(DANA)
        self.taken = False
        self.look()
        self.taken = True
        self.look()
        self.look()
        self.told('Dana Kim', 'Dana Kim')

    def test_reads_that_fail_are_told_when_it_lasts(self):
        def paca(down):
            self.server.instead = (503, b'down') if down else None
        for fail in (paca, lambda down: setattr(self.gh, 'down', GitHubError(502, 'down') if down else None),
                     lambda down: setattr(self.gh, 'down', SystemExit('no app') if down else None),
                     lambda down: setattr(self.cao, 'down', CaoError(0, 'down') if down else None),
                     lambda down: setattr(self.cao, 'before', TimeoutError('down') if down else None),
                     lambda down: setattr(self.cao, 'delivery', 'failed' if down else 'queued')):
            fail(True)
            for told in ((), (), ('no Story can be handed over: 3 reads in a row failed',), ()):
                self.look()
                self.told(*told)
            self.assertEqual(self.claims(), [('DEV-8', 'sending')] if self.cao.before else [])
            self.cao.messages.clear()
            fail(False)
            self.look()
            self.assertEqual(self.handed(), ['DEV-8'])
            self.cao.messages.clear()
            Claims(self.cfg).drop('DEV-8')
        self.cfg['paca_receiver']['read_error_limit'] = 1
        paca(True)
        self.look()
        self.told('1 reads in a row failed')
        with open(self.store.path('log.md')) as fh:
            self.assertIn('the pass failed (4 in a row): paca 503: down', fh.read())

    # Reminders ------------------------------------------------------------------------
    def test_a_cause_that_lasts_is_told_again_after_the_interval_and_not_when_it_is_gone(self):
        self.server.tasks[0]['assignee_ids'].append(DANA)
        for minutes, told in ((0, ('Dana Kim',)), (59, ()), (61, ('Dana Kim',)), (120, ()), (122, ('Dana Kim',))):
            self.look_later(minutes)
            self.told(*told)                            # each pass reads alerts.json, as after a restart
        self.cfg['watch']['remind_seconds'] = 600       # saved while the receiver runs
        self.look_later(133)
        self.told('Dana Kim')
        self.server.tasks[0]['assignee_ids'] = [CONDUCTOR]
        for minutes in (200, 300):
            self.look_later(minutes)
        self.assertEqual([alert for alert in self.alerts if 'Dana' in alert], [])
        self.assertEqual(self.handed(), ['DEV-8'])

    def test_each_kind_of_cause_is_told_again(self):
        def conductor_runs(runs):
            self.cao.terminals = ['c1'] if runs else []

        def paca_answers(answers):
            self.server.instead = None if answers else (503, b'down')
        self.cfg['paca_receiver']['read_error_limit'] = 1
        for ends_cause, words in ((conductor_runs, 'the conductor is not running'), (paca_answers, '1 reads in a row')):
            ends_cause(False)
            for minutes, told in ((0, (words,)), (59, ()), (61, (words.replace('1 reads', '3 reads'),))):
                self.look_later(minutes)
                self.told(*told)
            ends_cause(True)
            self.look_later(200)
            self.assertEqual(self.handed(), ['DEV-8'])
            self.told()
            self.cao.messages.clear()
            Claims(self.cfg).drop('DEV-8')
        self.look()
        for minutes, told in ((16, ('has not opened DEV-8',)), (75, ()), (77, ('has not opened DEV-8',))):
            self.look_later(minutes)
            self.told(*told)

    def test_a_reminder_that_no_channel_took_is_sent_again_at_the_next_pass(self):
        self.server.tasks[0]['assignee_ids'].append(DANA)
        self.look()
        self.taken = False
        self.look_later(61)
        self.taken = True
        self.look_later(62)
        self.look_later(63)
        self.told('Dana Kim', 'Dana Kim', 'Dana Kim')

    def test_a_cause_that_a_pass_does_not_look_at_is_not_told_again(self):
        self.stories(8, 9)
        self.gh.branches = ['story/DEV-8-login']
        self.look()
        self.told('GitHub already has the branch story/DEV-8-login')
        self.record('DEV-9', 'tasks', uid(109))
        self.look_later(61)                             # nobody asks GitHub about DEV-8 now
        self.pause(True)
        self.look_later(62)
        self.told()
        self.pause(False)
        self.record('DEV-9', 'merged', uid(109))
        self.set_status(9, 'Done')
        self.look_later(63)
        self.told('GitHub already has the branch story/DEV-8-login')

    # What the pass found --------------------------------------------------------------
    def assert_last_pass(self, startable, since=None, problem='', board_was_read=True, paused=False, need_person=()):
        """The file of the last pass says this; without `since` its Story is a new one. Returns the time of the pass."""
        with open(self.store.path('last_pass.json')) as fh:
            last_pass = json.load(fh)
        at = last_pass.pop('at')
        self.assertRegex(at, r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertEqual(last_pass, {
            'paused': paused, 'board_was_read': board_was_read,
            'startable_story': {'key': startable, 'since': since or at} if startable else None,
            'stories_that_need_person': [{'key': key, 'reason': reason} for key, reason in need_person],
            'problem': problem})
        return at

    def test_the_file_after_a_good_a_failed_and_a_paused_pass(self):
        self.stories(7, 8, 9)                           # DEV-9 only waits for its turn
        self.server.tasks[0]['assignee_ids'].append(DANA)
        need_person = [('DEV-7', 'it is assigned to a person: Dana Kim')]
        self.cao.terminals = []                         # DEV-8 could start, and is not handed over
        self.look()
        since = self.assert_last_pass('DEV-8', need_person=need_person)
        first_pages = [query for query in self.asked('/tasks') if 'cursor' not in query]
        self.assertEqual(len(first_pages), 1)           # the waiting Stories are read once, and not again for the file
        self.look_later(1)
        self.assertLess(since, self.assert_last_pass('DEV-8', since, need_person=need_person))
        self.server.instead = (503, b'down')
        self.look_later(2)
        self.assert_last_pass('DEV-8', since, 'paca 503: down', board_was_read=False)
        self.server.instead = None
        self.look_later(3)
        self.assert_last_pass('DEV-8', since, need_person=need_person)
        self.pause(True)
        self.look_later(4)
        self.assert_last_pass(None, board_was_read=False, paused=True)
        self.pause(False)
        self.look_later(5)
        self.assertLess(since, self.assert_last_pass('DEV-8', need_person=need_person))

    def test_the_time_of_the_story_that_could_start_begins_anew_for_another_and_after_none(self):
        self.cao.terminals = []
        self.look()
        self.stories(9)
        self.look_later(1)
        first = self.assert_last_pass('DEV-9')
        self.stories()
        self.look_later(2)
        self.assert_last_pass(None)
        self.stories(9)
        self.look_later(3)
        self.assertLess(first, self.assert_last_pass('DEV-9'))

    def test_a_paused_pass_that_fails_ends_the_time_too(self):
        self.cao.after = TimeoutError()                 # a claim is left, which the next pass asks CAO about
        self.look()
        self.pause(True)
        self.cao.down = CaoError(0, 'down')
        self.look()
        self.assert_last_pass(None, problem='cao 0: down', board_was_read=False, paused=True)

    def test_what_the_board_said_is_in_the_file_also_when_a_later_step_fails(self):
        self.stories(7, 8)
        self.server.tasks[0]['assignee_ids'].append(DANA)
        need_person = [('DEV-7', 'it is assigned to a person: Dana Kim')]
        self.taken = OSError('the alert failed')
        self.look()
        since = self.assert_last_pass('DEV-8', problem='the alert failed', need_person=need_person)
        self.taken, self.cao.delivery = True, 'failed'
        self.look_later(1)
        self.assert_last_pass('DEV-8', since, 'CAO did not deliver the message for DEV-8', need_person=need_person)
        self.cao.before = TimeoutError()                # an error without words
        self.look_later(2)
        self.assert_last_pass('DEV-8', since, 'TimeoutError', need_person=need_person)

    def test_the_file_is_there_also_when_the_alert_about_a_failed_pass_fails(self):
        self.cfg['paca_receiver']['read_error_limit'] = 1
        self.server.instead, self.taken = (503, b'down'), OSError('the alert failed')
        with self.assertRaisesRegex(OSError, 'the alert failed'):
            self.look()
        self.assert_last_pass(None, problem='paca 503: down', board_was_read=False)

    def test_of_a_broken_file_of_the_pass_before_nothing_is_taken_over(self):
        self.cao.terminals = []
        key, since = 'DEV-8', '2026-12-31T10:00:00Z'
        self.store.write('last_pass.json', {'startable_story': {'key': key, 'since': since}})
        self.look()
        self.assert_last_pass('DEV-8', since)           # so each of these would be, if it were right
        for startable in ({'key': key, 'since': '2026-13-31T10:00:00Z'}, {'key': key, 'since': '2026-12-31T10:00:0Z'},
                          {'key': key, 'since': '2026-1-2T3:4:5Z'}, {'key': key, 'since': 5}, {'key': key},
                          {'key': [key], 'since': since}, [key, since], key, None):
            self.store.write('last_pass.json', {'startable_story': startable})
            self.look()
            self.assert_last_pass('DEV-8')
        for text in ('null', '[]', '5', '{"startable_story": ', ''):
            with open(self.store.path('last_pass.json'), 'w') as fh:
                fh.write(text)
            self.look()
            self.assert_last_pass('DEV-8')
        self.server.instead = (503, b'down')            # such a pass takes over what it does not learn
        for wrong_key in ('no key', 'DEV-0', 'DEV-8\n', 8):
            self.store.write('last_pass.json', {'startable_story': {'key': wrong_key, 'since': since}})
            self.look()
            self.assert_last_pass(None, problem='paca 503: down', board_was_read=False)


if __name__ == '__main__':
    unittest.main()
