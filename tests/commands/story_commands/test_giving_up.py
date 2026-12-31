"""A Story that the team gives up: close --result abandoned of devloop story."""
import unittest
from unittest import mock

from commands.gate.facts import board_differences
from tests.helpers.paca import CONDUCTOR, DANA
from tests.helpers.story import OpenStoryCase, S, sha


class GivingUpTest(OpenStoryCase):
    GIVEN_UP = 'The team gives this Story up. HUMAN_DECISION: which disk'

    def test_a_story_that_is_given_up_says_why_and_goes_to_refinement(self):
        for asks in (False, True):
            with self.subTest(asks=asks):
                self.setUp()
                self.ask() if asks else self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
                self.written()
                self.assertIn(f'CLOSED {S} abandoned', self.give_up())
                self.assertEqual(self.written(),
                                 [(S, self.GIVEN_UP), *[(S, 'devloop-conductor')] * asks, (S, 'Refinement')])
                self.assertEqual((self.on_story(), self.status()), ([CONDUCTOR], 'Refinement'))
                self.assertEqual((self.record()['blocked'], self.next()), (None, 'CLOSED abandoned'))
                self.assertIn('is closed (abandoned)', self.st('sync', code=1))

    def test_a_person_may_move_only_a_story_that_is_given_up(self):
        for lost in (False, True):                                    # the write of its status before that
            with self.subTest(lost=lost):
                self.setUp()
                self.build()
                self.server.lose = (lambda paca: None) if lost else None
                self.move(S, 'In Progress' if lost else 'Review')         # where it goes next, but not by the team
                self.assertIn('BOARD_BEHIND' if lost else 'BOARD_REFUSED',
                              self.st('verify', '--head', sha(20), code=0 if lost else 11))
                self.works()
                self.move(S, 'Refinement')
                self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n', code=11)
                self.give_up()
                self.assertEqual(self.status(), 'Refinement')

    def test_a_story_is_given_up_only_when_a_last_look_finds_it_so(self):
        back, right = lambda: self.move(S, 'In Progress'), lambda: self.move(S, 'Refinement')
        for asks, change, undo in ((False, back, right), (True, back, right),
                                   (False, lambda: self.give(S, CONDUCTOR, DANA), lambda: self.give(S, CONDUCTOR))):
            with self.subTest(asks=asks):
                self.setUp()
                self.ask() if asks else self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
                right()                                                    # by hand, so nothing is left to write but ...
                self.failing('off', (403, b'forbidden')) if asks else setattr(self.server, 'lose', lambda paca: None)
                self.give_up(code=11 if asks else 9)                       # ... taking Dana off, or the comment
                self.works()
                change()
                self.assertIn(f'BOARD_REFUSED {S}', self.give_up(code=11))
                self.assertTrue(self.next().startswith('BLOCKED'))
                self.assertEqual({session['end'] for session in self.record()['sessions']}, {None})
                undo()
                self.give_up()
                self.assertTrue(all(session['end'] for session in self.record()['sessions']))
                self.assertEqual((self.on_story(), self.status()), ([CONDUCTOR], 'Refinement'))
        self.setUp()
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
        right()
        self.server.meanwhile = lambda: self.give(S, DANA)                 # just before the comment
        self.assertIn(f'TAKEN_OVER {S}', self.give_up(code=12))
        self.setUp()
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
        with mock.patch('shared.story.write_board.close_given_up', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.give_up()                                                 # all is written, and there it ended
        back()
        self.assertIn(f'BOARD_REFUSED {S}', self.give_up(code=11))

    def test_giving_up_with_the_board_off_writes_nothing(self):
        self.cfg['paca']['enabled'] = False
        self.assertIn(f'CLOSED {S} abandoned', self.give_up())
        self.assertEqual((self.written(), self.next()), ([], 'CLOSED abandoned'))
        self.server.instead = (503, b'down')
        self.assertEqual(board_differences(self.cfg, self.record()), [])      # the gate has the same switch

    def test_giving_up_stops_at_a_write_that_paca_refuses(self):
        for kind, asks, what, done in (
                ('comment', True, 'the comment that the team gives it up', 0),
                ('off', True, 'the assignee devloop-conductor', 1),
                ('off', False, "the status 'Refinement'", 1)):
            with self.subTest(what):
                self.setUp()
                self.ask() if asks else self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
                self.written()
                self.failing(kind, (403, b'forbidden'))
                out, note = self.give_up(code=11), f'{S} was to have {what}: paca 403'
                self.assertIn(f'BOARD_REFUSED {note}', out)
                self.assertIn(f'BLOCKED {S} reason=INFRASTRUCTURE', out)
                self.assertRegex(self.next(), f'^BLOCKED reason=INFRASTRUCTURE .* note={note}')
                self.assertNotIn('not_asked', self.next())
                self.works()
                self.assertEqual(len(self.written()), done + 1)          # the last one is what was refused
                self.give_up()
                self.assertEqual([c['content']['text'] for c in self.server.activities[456]].count(self.GIVEN_UP), 1)
                self.assertEqual((self.on_story(), self.status()), ([CONDUCTOR], 'Refinement'))

    def test_giving_up_goes_on_where_it_did_not_reach_paca(self):
        for kind in ('comment', 'off'):
            for lost in (False, True):                                    # done, and only the answer is missing
                for then, code in ((('close', '--result', 'abandoned'), 0), (('ack', '--note', 'n'), 0), (('sync',), 1)):
                    with self.subTest(kind, lost=lost, then=then[0]):
                        self.setUp()
                        self.ask()
                        self.failing(kind, (503, b'down'))
                        if lost:
                            self.server.meanwhile = lambda: 'content' in self.server.writes[-1][2] and kind == 'off' \
                                or setattr(self.server, 'lose', lambda paca: None)
                        self.assertIn(f'REPORT_PENDING {S}', self.give_up(code=9))
                        self.assertRegex(self.next(), f'^CLOSE --result abandoned not_done={S} was to have')
                        self.works()
                        out = self.st(*then, code=code)
                        self.assertIn('is closed' if code else 'CLOSED' if then[0] == 'close' else 'ACK', out)
                        texts = [c['content']['text'] for c in self.server.activities[456]]
                        self.assertEqual(texts.count(self.GIVEN_UP), 1)
                        self.assertEqual((self.on_story(), self.status()), ([CONDUCTOR], 'Refinement'))
                        self.assertEqual(self.next(), 'CLOSED abandoned')

    def test_no_approval_merges_a_story_that_is_being_given_up(self):
        self.st('block', '--reason', 'HUMAN_APPROVAL', '--note', 'too large')
        self.server.instead = (503, b'down')
        self.give_up(code=9)
        self.assertEqual(self.record()['blocked']['reason'], 'HUMAN_DECISION')     # the gate holds on this one
        self.works()
        self.give_up()
        self.assertEqual(self.written()[0], (S, 'The team gives this Story up. HUMAN_APPROVAL: too large'))


if __name__ == '__main__':
    unittest.main()
