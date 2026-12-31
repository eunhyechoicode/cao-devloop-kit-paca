"""The comment that says why a Story is stopped: which stops get it from the commands of devloop story, and when."""
import unittest
from unittest import mock

from shared.paca.api import Paca, PacaError
from shared.story.records import write_record
from tests.helpers.paca import DANA
from tests.helpers.story import OpenStoryCase, S, sha


def says(reason, note):
    return (f'The Story is stopped. {reason}: {note}\n\nThis is no question, so no comment answers it: the Story waits '
            'until the reason above is settled and the conductor goes on with it.')


class StopReasonCommentTest(OpenStoryCase):
    DISK_FULL = says('INFRASTRUCTURE', 'disk full')

    def posted(self):
        """These comments on the Story, the oldest first."""
        texts = [c['content']['text'] for c in reversed(self.server.activities.get(456, []))]
        return [text for text in texts if text.startswith('The Story is stopped. ')]

    def stop(self, note='disk full', code=0):
        return self.st('block', '--reason', 'INFRASTRUCTURE', '--note', note, code=code)

    def merge(self):
        """Merged, and Dana has two tasks after that; the comment does not reach Paca yet."""
        for key in ('APPAI-470', 'APPAI-471'):
            self.add(key, who=[DANA])
            self.st('add-task', '--task', key, '--summary', 's', '--owner', 'human', '--after-merge')
        self.build()
        self.merged = True
        self.failing('comment', (503, b'down'))
        self.assertIn('BOARD_BEHIND', self.st('merged'))
        self.works()

    def test_each_way_a_stop_begins_says_why(self):
        def over_the_limit():
            for n in range(4):
                self.result('verify', 'FAIL', sha(20), code=4 if n == 3 else 0)

        def refused():
            with mock.patch.object(Paca, 'set_status', side_effect=PacaError(403, 'forbidden')):
                self.st('verify', '--head', sha(20), code=11)

        def changed():
            self.move(S, 'Backlog')
            self.st('verify', '--head', sha(20), code=11)

        def changed_again():
            changed()
            self.move(S, 'Todo')
            self.assertIn('NOT_KEPT', self.st('resume', '--note', 'n', '--keep', S, 'chat', code=11))
        for begin, reason, note, count in (
                (self.stop, 'INFRASTRUCTURE', 'disk full', 1),
                (over_the_limit, 'RETRY_LIMIT', 'The pull request failed the build and test check 4 times.', 1),
                (refused, 'INFRASTRUCTURE', f"{S} was to have the status 'Review': paca 403", 1),
                (changed, 'HUMAN_DECISION', f"{S} was to have the status 'Review': paca 0", 1),
                (changed_again, 'HUMAN_DECISION', f'{S} was changed again', 2)):
            with self.subTest(begin.__name__):
                self.setUp()
                self.build()
                begin()
                stop = self.record()['blocked']
                self.assertEqual((stop['reason'], stop['note'][:len(note)]), (reason, note))
                self.assertEqual((self.posted()[-1], len(self.posted())), (says(reason, stop['note']), count))

    def test_a_question_leaves_out_only_what_it_says_itself(self):
        self.ask()
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
        self.assertEqual(self.posted(), [])
        which_size = says('HUMAN_DECISION', 'which size')
        for reason, note, texts in (('HUMAN_DECISION', 'which size', [which_size]),
                                    ('INFRASTRUCTURE', 'disk full', [which_size, self.DISK_FULL])):
            self.st('block', '--reason', reason, '--note', note)
            self.assertEqual(self.posted(), texts)
            self.assertIn('waits for an answer', self.st('resume', '--note', 'n', code=1))

    def test_giving_up_and_a_persons_refinement_get_none(self):
        self.move(S, 'Refinement')
        self.st('sync', code=11)
        self.st('ack', '--note', 'n')
        self.move(S, 'In Progress')
        self.st('sync')
        self.assertEqual(self.posted(), [])
        self.failing('comment', (503, b'down'))
        self.stop()
        self.works()
        with mock.patch.object(Paca, 'set_status', side_effect=PacaError(403, 'forbidden')):
            self.assertIn(f'BLOCKED {S} reason=INFRASTRUCTURE', self.give_up(code=11))
            self.st('close', '--result', 'merged', code=11)               # the wrong word: it gives up all the same
        self.give_up()
        self.assertEqual(self.posted(), [])

    def test_the_same_note_is_posted_once_and_another_one_once_more(self):
        final_check = says('INFRASTRUCTURE', 'the final check')
        for note, texts in (('disk full', [self.DISK_FULL]), ('disk full', [self.DISK_FULL]),
                            ('the final check', [self.DISK_FULL, final_check]),
                            ('disk full', [self.DISK_FULL, final_check])):
            self.stop(note)
            self.st('ack', '--note', 'n')
            self.assertEqual(self.posted(), texts)
        for end in (('resume',), ('block', '--reason', 'DEPENDENCY')):    # then it is a new stop
            self.st(*end, '--note', 'n')
            self.server.activities.clear()
            self.stop()
            self.assertEqual(self.posted(), [self.DISK_FULL])

    def test_a_comment_whose_answer_was_lost_is_looked_for_first(self):
        for asks, again, code in ((False, ('ack',), 0), (False, ('block', '--reason', 'INFRASTRUCTURE'), 0),
                                  (True, ('resume',), 1)):                # refused, as a question waits
            with self.subTest(again[0]):
                self.setUp()
                if asks:
                    self.ask()
                self.server.lose = lambda paca: None
                self.assertIn('BOARD_BEHIND', self.stop())
                self.works()
                self.st(*again, '--note', 'disk full', code=code)
                self.assertEqual(self.posted(), [self.DISK_FULL])
                [reason_comment] = self.record()['blocked']['reason_comments']
                self.assertEqual(reason_comment['comment'], self.server.activities[456][0]['id'])

    def test_a_stop_that_has_ended_is_not_told_any_more(self):
        self.failing('comment', (503, b'down'))
        self.stop()
        self.works()
        self.st('resume', '--note', 'n')
        self.st('ack', '--note', 'n')
        self.assertEqual(self.posted(), [])

    def test_a_comment_that_fails_changes_nothing_else(self):
        for how in ((403, b'forbidden'), (503, b'down')):
            with self.subTest(how):
                self.setUp()
                self.comment(DANA, self.DISK_FULL)                        # there before, so it is not this one
                self.failing('comment', how)
                out = self.stop()                                         # exit code 0
                self.assertIn(f'BOARD_BEHIND {S} was to have the comment that says why it is stopped: paca {how[0]}',
                              out)
                self.assertIn(f'BLOCKED {S} reason=INFRASTRUCTURE\n', out)
                self.assertNotIn('BOARD_REFUSED', out)
                self.assertEqual(self.record()['blocked']['note'], 'disk full')
                self.works()
                self.assertEqual(self.st('ack', '--note', 'n'), 'ACK\n')
                self.assertEqual(self.posted(), [self.DISK_FULL] * 2)

    def test_a_story_that_a_person_took_deleted_or_stopped_gets_none(self):
        read_comments = Paca.comments
        for act, says_so, code in ((lambda: self.give(S, DANA), f'TAKEN_OVER {S}', 12),
                                   (lambda: self.server.tasks.remove(self.item(S)), f'DELETED {S}', 12),
                                   (lambda: self.move(S, 'Refinement'), f'BLOCKED {S} reason=REFINEMENT', 11)):
            for meanwhile in (False, True):
                with self.subTest(says_so, meanwhile=meanwhile):
                    self.setUp()

                    def comments(*args):
                        found = read_comments(*args)
                        act()
                        return found
                    if not meanwhile:
                        act()
                    with mock.patch.object(Paca, 'comments', comments if meanwhile else read_comments):
                        self.assertIn(says_so, self.stop(code=code))
                    self.assertEqual(self.posted(), [])
        self.st('ack', '--note', 'n')
        self.assertEqual(self.posted(), [])                               # it stands in Refinement still
        self.move(S, 'In Progress')
        self.st('sync')
        self.assertEqual(self.posted(), [self.DISK_FULL])                 # the stop under the Refinement

    def test_a_sync_tells_only_what_is_left_of_the_stop(self):
        left = says('AFTER_MERGE', 'after the merge: APPAI-471')
        for done, texts in ((['APPAI-470'], [left]), (['APPAI-470', 'APPAI-471'], [])):
            with self.subTest(done):
                self.setUp()
                self.merge()
                for key in done:
                    self.move(key, 'Done')
                self.st('sync')
                self.st('merged')                                         # once more: the same stop
                self.assertEqual(self.posted(), texts)

    def test_a_write_that_is_refused_before_the_look_at_the_board_says_why_at_once(self):
        self.build()
        self.server.instead = (503, b'down')
        self.st('verify', '--head', sha(20))
        self.works()
        self.move(S, 'Backlog')
        self.assertIn('BOARD_REFUSED', self.st('sync', code=11))
        self.assertEqual(self.posted(), [says('HUMAN_DECISION', self.record()['blocked']['note'])])
        self.assertIn('BOARD_REFUSED', self.st('ack', '--note', 'n', code=11))    # the write is still due
        self.assertEqual(len(self.posted()), 1)

    def test_a_sync_that_cannot_read_the_board_says_why_before_it_ends(self):
        self.failing('comment', (503, b'down'))
        self.stop()
        self.works()
        for _ in range(2):
            with mock.patch.object(Paca, 'subtasks', side_effect=PacaError(503, 'down')):
                self.assertTrue(self.st('sync', code=1).startswith(f'PACA_UNREADABLE {S}: paca 503: down\n'))
            self.assertEqual(self.posted(), [self.DISK_FULL])

    def test_a_close_says_why_only_when_the_story_stays_stopped(self):
        self.merge()
        for _ in range(2):
            self.assertIn('HUMAN_OPEN APPAI-470,APPAI-471\n', self.st('close', '--result', 'merged', code=5))
            self.assertEqual(self.posted(), [says('AFTER_MERGE', 'after the merge: APPAI-470, APPAI-471')])
        self.setUp()
        self.build()
        self.to_done()
        self.failing('comment', (503, b'down'))
        self.stop()
        self.works()
        self.assertIn(f'CLOSED {S} merged', self.st('close', '--result', 'merged'))
        self.assertEqual(self.posted(), [])

    def test_with_the_board_off_nothing_is_posted(self):
        self.cfg['paca']['enabled'] = False
        self.assertEqual(self.stop(), f'BLOCKED {S} reason=INFRASTRUCTURE\n')
        self.assertEqual(self.posted(), [])

    def test_a_story_that_was_stopped_before_there_was_this_comment_goes_on(self):
        self.stop()
        record = self.record()
        del record['blocked']['reason_comments']
        write_record(self.cfg, record)
        self.server.activities.clear()
        self.st('ack', '--note', 'n')
        self.assertEqual(self.posted(), [self.DISK_FULL])
        self.assertIn('RESUMED', self.st('resume', '--note', 'n'))


if __name__ == '__main__':
    unittest.main()
