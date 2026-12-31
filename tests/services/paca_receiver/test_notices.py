"""services/paca_receiver/notices.py and how handover.py tells what it finds: an answer or a stop on the board reaches
the conductor once. The record is made and read by commands/story.py itself, on the board of
tests/helpers/story.py."""
import itertools
import json
import unittest
from unittest import mock

from tests.helpers.receiver import Killed, Passes
from services.paca_receiver.notices import next_notice
from shared.cao.api import CaoError
from shared.paca.api import Paca
from shared.story.claims import Claims, Refused
from shared.story.records import write_record
from tests.helpers.github import GitHub
from tests.helpers.paca import CONDUCTOR, DANA, DEVELOPER, HELPER, activity, member, uid
from tests.helpers.story import LEE, S, StoryCase

FROM = 'this message is from the receiver (devloop-paca-receiver), not from an agent, so do not reply to it.'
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
                f'Run devloop story resume for this Story, which looks at the board again and decides; {FROM}']

    def stop(self, how):
        return [f'DEVLOOP STOP story={S} why={how}', 'Do nothing more for this Story but run devloop story sync for '
                f'it, which looks at the board again and records the end; {FROM}']

    def halt(self):
        return [f'DEVLOOP STOP story={S} why=refinement', 'Do nothing more for this Story but run devloop story sync '
                f'for it, which looks at the board again and records the stop; {FROM}']

    def back(self):
        return [f'DEVLOOP BACK story={S}', 'A person set the status back. Run devloop story sync for this Story, which '
                f'looks at the board again and decides; {FROM}']

    def refine(self):
        """A person stops the Story, the conductor records it, and the person sets the status back."""
        self.move(S, 'Refinement')
        self.st('sync', code=11)
        self.move(S, 'In Progress')

    def task_done(self, *keys):
        return [f'DEVLOOP TASK_DONE story={S}', ', '.join(keys),
                f'Run devloop story sync for this Story, which looks at the board again and decides; {FROM}']

    def merge(self, *keys, early=()):
        """The Story is merged, and Dana has these tasks: `early` ones before the merge, the others after it."""
        for key in (*early, *keys):
            self.add(key, who=[DANA])
            self.st('add-task', '--task', key, '--summary', 's', '--owner', 'human', *['--after-merge'] * (key in keys))
        self.build()
        self.merged = True
        self.st('merged')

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
        with mock.patch('shared.story.records.time_text',
                        lambda _: '2026-12-25T00:{:02d}:{:02d}Z'.format(*divmod(next(clock), 60))):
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
        record = self.record()
        give_up()                                               # after the receiver read the record
        self.assertIsNone(next_notice(self.cfg, record, Paca(self.cfg)))
        self.look()
        self.assertEqual((self.status(), self.sent(), self.notices()), ('Refinement', [], []))

    # A person's task after the merge ---------------------------------------------------------
    def test_each_task_after_the_merge_is_told_once_and_the_last_one_ends_the_wait(self):
        self.merge('APPAI-470', 'APPAI-471')
        self.look()
        self.assertEqual(self.sent(), [])
        self.server.writes.clear()
        for key, says, then in (('APPAI-470', 'HUMAN_OPEN APPAI-471', 'BLOCKED reason=AFTER_MERGE resume=done '
                                 'step=after-merge note=after the merge: APPAI-471'),
                                ('APPAI-471', f'RESUMED {S} reason=AFTER_MERGE', 'REPORT result')):
            self.move(key, 'Done')
            record = self.record()
            self.pause(True)                             # the team would go on
            self.look()
            self.assertEqual((self.sent(), self.notices()), ([], []))
            self.pause(False)
            self.look()
            self.look()
            self.assertEqual((self.sent(), self.record()), ([self.task_done(key)], record))
            self.assertIn(says, self.st('sync'))
            self.assertEqual(self.next(), then)
            self.look()
            self.assertEqual((self.sent(), self.notices(), self.server.writes), ([], [], []))
            if key == 'APPAI-470':
                self.assertIn('HUMAN_OPEN APPAI-471', self.st('close', '--result', 'merged', code=5))
        self.st('result', '--tests', 'ok')
        for step in ('field', 'comment'):
            self.st('reported', '--step', step)
        self.assertIn(f'CLOSED {S} merged', self.st('close', '--result', 'merged'))
        self.assertEqual((self.look(), self.sent()), (None, []))

    def test_the_numbers_that_the_close_writes_on_the_board_lead_to_nothing(self):
        self.cfg['paca']['custom_fields']['fix_rounds'] = 'cost'
        self.merge()
        self.report()
        claims, states = Claims(self.cfg).all(), []
        # At each write: the board event of the numbers may come while the command still runs.
        self.server.meanwhile = lambda: states.append(self.record()['state'])
        self.st('close', '--result', 'merged')
        self.assertEqual((self.item(S)['custom_fields'], states), ({'cost': 0}, ['merged', 'merged']))
        self.assertEqual(self.look(), None)
        self.assertEqual((self.sent(), self.handed(), self.alerts), ([], [], []))
        self.assertEqual(Claims(self.cfg).all(), claims)

    def test_the_time_logs_that_the_close_writes_on_the_board_lead_to_nothing(self):
        self.cfg['paca']['time_logging'] = True
        self.merge()
        self.report()
        record = self.record()
        record['history'][0]['at'] = '2026-12-01T00:00:00Z'
        starts = next(e for e in record['history'] if e['event'] == 'task')
        starts['at'] = '2026-12-01T00:05:00Z'                       # its step lasts long enough for a time log
        write_record(self.cfg, record)
        claims, looks = Claims(self.cfg).all(), []
        self.server.writes.clear()
        # The board event of each write comes while the command still runs.
        self.server.meanwhile = lambda: looks.append((self.look(), self.record()['state']))
        self.st('close', '--result', 'merged')
        self.assertIn('minutes_spent', self.server.writes[-1][2])
        self.assertEqual(looks, [(None, 'merged')] * 2)             # the comment with the table and the time log
        self.assertEqual(self.look(), None)
        self.assertEqual((self.sent(), self.handed(), self.alerts), ([], [], []))
        self.assertEqual((Claims(self.cfg).all(), self.record()['blocked']), (claims, None))

    def test_a_task_that_is_done_again_and_one_more_before_the_sync(self):
        clock = itertools.count()
        with mock.patch('shared.story.records.time_text',
                        lambda _: '2026-12-25T00:{:02d}:{:02d}Z'.format(*divmod(next(clock), 60))):
            self.merge('APPAI-470', 'APPAI-471')
            for _ in range(2):
                self.move('APPAI-470', 'Done')
                self.look()
                self.assertEqual(self.sent(), [self.task_done('APPAI-470')])
                self.st('sync')
                self.move('APPAI-470', 'Todo')           # and no pass came before the next sync
                self.st('sync')
        for told in (['APPAI-470'], ['APPAI-470', 'APPAI-471']):         # the second one before any sync
            self.move(told[-1], 'Done')
            self.look()
            self.assertEqual(self.sent(), [self.task_done(*told)])

    def test_what_is_no_persons_task_after_the_merge(self):
        reads = lambda: [q for _, q in self.server.seen if q.get('parent_task_id')]
        self.add('APPAI-470', who=[DANA])
        self.st('add-task', '--task', 'APPAI-470', '--summary', 's', '--owner', 'human', '--after-merge')
        self.st('sync')
        self.move('APPAI-470', 'Done')                   # before the merge
        self.server.seen.clear()
        self.look()
        self.assertEqual((self.sent(), reads()), ([], []))
        self.setUp()
        self.merge(early=['APPAI-469'])                  # merged by hand, with a task for before the merge open
        self.move('APPAI-469', 'Done')
        self.server.seen.clear()
        self.look()
        self.assertEqual((self.sent(), reads()), ([], []))
        for who in ([], [DEVELOPER], [HELPER], [DANA, DEVELOPER]):
            self.setUp()
            self.merge('APPAI-470')
            self.add('APPAI-480', who=[DANA], status='Done')       # not in the record
            self.move('APPAI-470', 'Review')
            self.look()
            self.give('APPAI-470', *who)                 # it is not, or not only, a person's now
            self.move('APPAI-470', 'Done')
            self.look()
            self.assertEqual((self.sent(), self.notices()), ([], []), who)
            self.st('sync', code=10)
            self.assertTrue(self.next().startswith('BLOCKED reason=AFTER_MERGE'))

    def test_a_task_after_the_merge_and_a_stop_do_not_hide_each_other(self):
        for first in (True, False):                      # it is done before the stop, or while it stands
            self.setUp()
            self.merge('APPAI-470')
            if first:
                self.move('APPAI-470', 'Done')
                self.look()
                self.assertEqual(self.sent(), [self.task_done('APPAI-470')])
            self.move(S, 'Refinement')
            self.look()
            self.assertEqual(self.sent(), [self.halt()])
            self.st('sync', code=11)
            self.move('APPAI-470', 'Done')
            self.look()
            self.assertEqual((self.sent(), self.notices()), ([], []))
            self.move(S, 'In Progress')
            self.look()
            self.look()
            self.assertEqual(self.sent(), [self.back()])
            self.assertIn(f'RESUMED {S} reason=AFTER_MERGE', self.st('sync'))
            self.look()
            self.assertEqual((self.sent(), self.next()), ([], 'REPORT result'))

    def test_a_task_after_the_merge_comes_after_an_answer(self):
        self.merge('APPAI-470')
        self.ask()
        self.st('merged')                                # again, for devloop-pr-watch's line that came late
        self.move('APPAI-470', 'Done')
        made = self.comment(DANA)
        self.look()
        self.assertEqual(self.sent(), [self.answer(f'comment {made}')])
        self.st('resume', '--note', 'n')
        self.look()
        self.assertEqual(self.sent(), [self.task_done('APPAI-470')])
        self.st('sync')
        self.assertEqual(self.next(), 'REPORT result')

    def test_without_a_board_nothing_is_told(self):
        self.move(S, 'Refinement')
        self.cfg['paca']['enabled'] = False
        self.look()
        self.cfg['paca']['enabled'] = True
        write_record(self.cfg, dict(self.record(), story_id=None, board={'seen': {}}))   # opened with it off
        self.look()
        self.assertEqual((self.sent(), self.notices(), self.store.read('failures.json', None)), ([], [], 0))

    # Once, and only when it can be told --------------------------------------------------
    def test_a_lost_answer_of_cao_and_a_restart(self):
        for act in (lambda: self.comment(DANA), lambda: self.give(S, DANA), lambda: self.move(S, 'Refinement'),
                    self.refine, lambda: self.setUp() or self.merge('APPAI-470') or self.move('APPAI-470', 'Done')):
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
