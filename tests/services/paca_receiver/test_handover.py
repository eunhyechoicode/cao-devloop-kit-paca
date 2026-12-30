"""services/paca_receiver/handover.py: one Story, once, to the conductor that runs, and what the user is told. Paca,
GitHub and CAO are the stand-ins of tests/helpers/."""
import fcntl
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


if __name__ == '__main__':
    unittest.main()
