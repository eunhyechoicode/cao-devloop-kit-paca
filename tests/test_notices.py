"""paca-receiver/notices.py and how handover.py tells what it finds: an answer or a stop on the board reaches the
conductor once. The record is made and read by story.py itself, on the board of tests/test_story_flow.py."""
import itertools
import json
import unittest
from unittest import mock

from test_handover import Killed, Passes  # first: it finds the folders of the receiver
import notices
import story
from cao_api import CaoError
from paca_api import Paca
from story_store import Claims, Refused
from test_choose import GitHub
from test_paca_api import CONDUCTOR, DANA, DEVELOPER, HELPER, activity, member, uid
from test_story_flow import LEE, S, StoryCase

FROM = 'this message is from the receiver (paca-receiver), not from an agent, so do not reply to it.'
SECRET = 'The words of a person.'


class NoticeTest(Passes, StoryCase):
    def setUp(self):
        super().setUp()
        self.gh, self.seen = GitHub(), 0
        self.server.lists['/members'].append(member(LEE, 'human', 'lee', 'Lee'))
        self.open()

    def ask(self, note='which disk'):
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', note, '--ask', DANA)

    def comment(self, author):
        new = dict(activity(27, 'comment', author, 'Name', {'text': SECRET}), id=uid(next(self.server.ids)))
        self.server.activities.setdefault(456, []).insert(0, new)
        return new['id']

    def sent(self):
        """The messages since the last call, without the claims in their second lines."""
        out = [m['message'].splitlines() for m in self.cao.messages[::-1][self.seen:]]
        self.seen += len(out)
        for lines in out:
            self.assertRegex(lines.pop(1), r'^claim=[0-9a-f]{8}$')
        return out

    def answer(self, where):
        return [f'DEVLOOP ANSWER story={S}', where,
                f'Run story.py resume for this Story, which looks at the board again and decides; {FROM}']

    def stop(self, how):
        return [f'DEVLOOP STOP story={S} why={how}', 'Do nothing more for this Story but run story.py sync for it, '
                f'which looks at the board again and records the end; {FROM}']

    def halt(self):
        return [f'DEVLOOP STOP story={S} why=refinement', 'Do nothing more for this Story but run story.py sync for '
                f'it, which looks at the board again and records the stop; {FROM}']

    def back(self):
        return [f'DEVLOOP BACK story={S}', 'A person set the status back. Run story.py sync for this Story, which '
                f'looks at the board again and decides; {FROM}']

    def refine(self):
        """A person stops the Story, the conductor records it, and the person sets the status back."""
        self.move(S, 'Refinement')
        self.st('sync', code=11)
        self.move(S, 'In Progress')

    def notices(self):
        return [(row['about'].split()[0], row['state']) for row in Claims(self.cfg).notices()]

    # An answer ------------------------------------------------------------------------
    def test_an_answer_is_told_once_and_resume_takes_it(self):
        for act in (lambda: self.comment(DANA), lambda: self.comment(LEE), lambda: self.give(S, CONDUCTOR)):
            self.setUp()
            self.look()
            self.ask()
            self.look()
            self.assertEqual(self.sent(), [])
            made = act()
            self.comment(DEVELOPER)                      # the newest is none
            self.server.writes.clear()
            record = self.record()
            self.look()
            self.look()
            where = f'comment {made}' if made else 'left the Story'
            self.assertEqual(self.sent(), [self.answer(where)])
            self.assertEqual((self.record(), self.server.writes, self.alerts), (record, [], []))
            with open(self.store.path('log.md')) as log, open(Claims(self.cfg).path) as claims:
                self.assertNotIn(SECRET, log.read() + claims.read())
            self.st('resume', '--note', 'n')
            self.assertIn(where, json.dumps(self.record()['history']))
            self.look()
            self.assertEqual((self.sent(), self.notices()), ([], []))

    def test_a_second_question_gets_its_own_message(self):
        for note, between in (('which disk', True), ('which size', False), ('which size', True)):
            self.ask(note)
            if between:                                  # an answer to the one before is none to this one
                self.look()
                self.assertEqual(self.sent(), [])
            made = self.comment(DANA)
            self.look()
            self.assertEqual(self.sent(), [self.answer(f'comment {made}')])
            self.st('resume', '--note', 'n')

    def test_what_is_no_answer(self):
        self.comment(DANA)                               # before the question
        self.ask()
        for author in (DEVELOPER, CONDUCTOR, HELPER, None, uid(99)):   # HELPER is an agent, 99 no member any more
            self.comment(author)
        self.look()
        self.st('resume', '--note', 'n', code=1)
        self.assertEqual((self.sent(), self.notices()), ([], []))

    def test_a_question_whose_id_the_record_does_not_know(self):
        self.server.lose = lambda paca: None             # Paca has the comment, and its answer is lost
        self.ask()
        self.server.lose = None
        made = self.comment(DANA)
        self.look()
        self.assertEqual(self.sent(), [self.answer(f'comment {made}')])
        self.st('ack', '--note', 'n')                    # now the record knows it
        self.look()
        self.assertEqual(self.sent(), [])

    # A stop ---------------------------------------------------------------------------
    def test_a_stop_is_told_once_also_while_an_answer_waits(self):
        def delete():
            self.server.tasks.remove(self.item(S))
        for asked in (False, True):
            for how, act in (('taken_over', lambda: self.give(S, DANA)), ('deleted', delete)):
                self.setUp()
                if asked:
                    self.ask()
                    self.comment(DANA)
                act()
                self.look()
                self.look()
                self.assertEqual(self.sent(), [self.stop(how)])
                self.assertIn(how.upper(), self.st('sync', code=12))
                self.look()
                self.assertEqual((self.sent(), self.notices()), ([], []))

    def test_a_story_that_came_back_can_be_taken_away_again(self):
        for _ in range(2):
            self.give(S, DANA)
            self.look()
            self.assertEqual(self.sent(), [self.stop('taken_over')])
            self.give(S, CONDUCTOR)
            self.look()
            self.assertEqual((self.sent(), self.notices()), ([], []))

    def test_after_a_stop_the_next_story_goes(self):
        self.add('APPAI-500', 'Story', [CONDUCTOR], parent=None)
        self.give(S, DANA)
        self.look()
        self.st('sync', code=12)
        self.look()
        self.assertEqual(self.handed(), [f'{S} why=taken_over', 'APPAI-500'])

    # A person's Refinement --------------------------------------------------------------
    def test_refinement_and_the_status_set_back_are_told_once_each_time(self):
        self.server.writes.clear()
        for status, code, told in (('Refinement', 11, self.halt()), ('In Progress', 0, self.back())) * 2:
            self.move(S, status)
            record = self.record()
            self.look()
            self.look()
            self.assertEqual((self.sent(), self.record()), ([told], record))
            self.st('sync', code=code)
            self.look()
            self.assertEqual((self.sent(), self.notices()), ([], []))
        self.assertEqual((self.server.writes, self.record()['blocked'], self.alerts), ([], None, []))

    def test_a_second_one_is_told_also_when_no_pass_came_in_between(self):
        clock = itertools.count()
        with mock.patch.object(story, 'now', lambda: '2026-12-25T00:{:02d}:{:02d}Z'.format(*divmod(next(clock), 60))):
            for _ in range(2):
                self.move(S, 'Refinement')
                self.look()
                self.assertEqual(self.sent(), [self.halt()])
                self.st('sync', code=11)
                self.move(S, 'In Progress')
                self.st('sync')                                 # the person said it in chat
            self.refine()
            for _ in range(2):
                self.look()
                self.assertEqual(self.sent(), [self.back()])
                self.move(S, 'Refinement')
                self.st('sync')
                self.move(S, 'In Progress')

    def test_an_answer_and_the_status_set_back_are_two_things(self):
        self.ask()
        self.refine()
        made = self.comment(DANA)
        self.look()
        self.assertEqual(self.sent(), [self.back()])
        self.st('sync')
        self.look()
        self.assertEqual(self.sent(), [self.answer(f'comment {made}')])

    def test_what_the_team_does_with_refinement_is_not_told(self):
        def give_up(code=0):
            self.st('close', '--result', 'abandoned', code=code)
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n')
        self.server.lose = lambda paca: None                    # it did not get to the end
        give_up(9)
        self.server.lose = None
        self.move(S, 'Refinement')
        self.look()
        self.assertEqual((self.sent(), self.notices()), ([], []))
        self.setUp()
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n')
        with mock.patch.object(notices, 'the_story', lambda *a, real=notices.the_story: give_up() or real(*a)):
            self.look()                                         # it is given up after the receiver read the record
        self.assertEqual((self.status(), self.sent(), self.notices()), ('Refinement', [], []))

    def test_without_a_board_nothing_is_told(self):
        self.move(S, 'Refinement')
        self.cfg['paca']['enabled'] = False
        self.look()
        self.cfg['paca']['enabled'] = True
        story.write_story(self.cfg, dict(self.record(), story_id=None, board={'seen': {}}))   # opened with it off
        self.look()
        self.assertEqual((self.sent(), self.notices(), self.store.read('failures.json', None)), ([], [], 0))

    # Once, and only when it can be told --------------------------------------------------
    def test_a_lost_answer_of_cao_and_a_restart(self):
        for act in (lambda: self.comment(DANA), lambda: self.give(S, DANA), lambda: self.move(S, 'Refinement'),
                    self.refine):
            for name, error in (('before', Killed()), ('after', Killed()), ('before', CaoError(500, 'no')),
                                ('after', TimeoutError())):
                self.setUp()
                self.ask()
                act()
                setattr(self.cao, name, error)
                if isinstance(error, Killed):
                    with self.assertRaises(Killed):
                        self.look()
                else:
                    self.look()
                self.assertEqual([state for _, state in self.notices()], ['sending'])
                setattr(self.cao, name, None)
                self.look()
                self.look()
                self.assertEqual(len(self.cao.messages), 1)
                self.assertEqual([state for _, state in self.notices()], ['delivered'])

    def test_one_that_cao_did_not_type_is_sent_again(self):
        self.give(S, DANA)
        self.cao.delivery = 'failed'
        self.look()
        self.assertEqual(self.notices(), [])
        self.cao.delivery = 'queued'
        self.look()
        self.assertEqual(self.notices(), [('stop', 'delivered')])

    def test_while_paused_a_stop_is_told_and_an_answer_waits(self):
        self.ask()
        self.pause(True)
        made = self.comment(DANA)
        self.look()
        self.assertEqual((self.sent(), self.notices()), ([], []))
        self.pause(False)
        with mock.patch.object(Paca, 'comments', lambda *a, real=Paca.comments: self.pause(True) or real(*a)):
            self.look()                                  # the pause begins while the board is read
        self.assertEqual((self.sent(), self.notices()), ([], []))
        self.pause(False)
        self.look()
        self.assertEqual(self.sent(), [self.answer(f'comment {made}')])
        self.pause(True)
        self.move(S, 'Refinement')
        self.look()
        self.assertEqual(self.sent(), [self.halt()])
        self.st('sync', code=11)
        self.move(S, 'In Progress')
        self.look()                                      # the team would go on
        self.assertEqual((self.sent(), self.notices()), ([], []))
        self.pause(False)
        self.look()
        self.assertEqual(self.sent(), [self.back()])
        self.pause(True)
        self.give(S, DANA)
        self.look()
        self.assertEqual(self.sent(), [self.stop('taken_over')])

    def test_a_board_or_a_cao_that_cannot_be_read_tells_nothing(self):
        def paca(down):
            self.server.instead = (503, b'down') if down else None

        def cao(down):
            self.cao.down = CaoError(0, 'down') if down else None
        for fail in (paca, cao):
            for act in (lambda: self.comment(DANA), lambda: self.give(S, DANA)):
                self.setUp()
                self.ask()
                act()
                fail(True)
                for told in ((), (), ('the conductor may not hear of an answer or a stop on the board.',)):
                    self.look()
                    self.told(*told)
                self.assertEqual((self.sent(), self.notices()), ([], []))
                fail(False)
                self.look()
                self.assertEqual(len(self.sent()), 1)
                fail(True)
                self.look()
                fail(False)
                self.look()
                self.assertEqual(self.sent(), [])        # what was told stays told

    def test_a_conductor_that_does_not_run(self):
        self.give(S, DANA)
        self.cao.terminals = []
        self.look()
        self.look()
        self.assertEqual((self.sent(), self.notices()), ([], []))
        self.told('the conductor is not running')
        self.cao.terminals = ['c1']
        self.look()
        self.assertEqual(self.sent(), [self.stop('taken_over')])

    def test_a_notice_holds_no_place(self):
        claims = Claims(self.cfg)
        claims.put('APPAI-500', uid(600), 'delivered', 'stop deleted')   # a Story without a record
        self.assertEqual((claims.given(), claims.busy()), ([], [S]))
        with self.assertRaisesRegex(Refused, f'^ACTIVE {S}'):
            claims.check('APPAI-500', uid(601))          # and not MISMATCH
        claims.put('APPAI-500', uid(601), 'sending')
        claims.drop('APPAI-500')
        self.assertEqual([(row['about'], row['story_id']) for row in claims.notices()], [('stop deleted', uid(600))])
        self.assertEqual(len(claims.all()), 2)           # with that of the open Story


if __name__ == '__main__':
    unittest.main()
