"""services/paca_receiver/comment_reader.py: a new comment from its webhook to what a person hears of it, with the real
start against the stand-in for Paca, also while the board reader clears the sessions."""
import queue
import threading
import unittest
from unittest import mock

from services.paca_receiver.board_reader import board_reader_loop
from services.paca_receiver.board_webhook import check_webhook
from services.paca_receiver.comment_reader import comment_reader_loop
from services.paca_receiver.tell_failed_start import tell_failed_start  # noqa: F401 - for the patch there
from shared.store import Store
from tests.helpers.paca import CONDUCTOR, DANA, STATUS, activity, block, uid
from tests.helpers.receiver import SECRET, DraftCase, SettingsStay, body, settings, signed

READ_AFTER_START = {'event': 'start_by_comment', 'task_id': uid(120)}


class NewComments(queue.Queue):
    """Ends the comment reader of a test, with queue.Empty, when no comment waits any more."""

    def get(self):
        return super().get(False)


class CommentReaderTest(DraftCase):
    def setUp(self):
        super().setUp()
        self.cfg.update(settings(self.dir), paca=self.conf)
        self.store, self.board_events = Store(self.cfg, 'devloop-paca-receiver'), queue.Queue(1)
        self.alerts = []

    def new_comment(self, number=25):
        """DANA comments "start" on the draft. Returns the board event that the webhook of this comment makes."""
        self.server.activities.setdefault(20, []).insert(
            0, activity(number, 'comment', DANA, 'Dana Kim', [block('paragraph', 'start')]))
        raw = body('task.comment.added', task_id=uid(120), data={'comment_id': uid(500 + number)})
        return check_webhook(self.cfg, SECRET.encode(), signed(raw), lambda n: raw[:n])[2]

    def notify(self, cfg, store, title, body):
        self.alerts.append(body)
        return True

    def handle(self, *new_comments):
        """Runs the comment reader until it has handled these."""
        waiting = NewComments()
        for new_comment in new_comments:
            waiting.put(new_comment)
        with mock.patch('services.paca_receiver.tell_failed_start.notify_user', self.notify), \
                self.assertRaises(queue.Empty):
            comment_reader_loop(SettingsStay(self.cfg), self.store, waiting, self.board_events)

    def log_text(self):
        with open(self.store.path('log.md')) as fh:
            return fh.read()

    def test_a_comment_starts_the_draft_before_a_clearing_ends_and_the_board_is_read_after_that(self):
        found, clearing, go, went_on = [], threading.Event(), threading.Event(), []
        self.addCleanup(go.set)

        def look(cfg, store):
            found.append(self.draft['status_id'])
            if len(found) == 2:
                raise SystemExit
            clearing.set()
            went_on.append(go.wait(20))     # False when the start below waits for the end of this
        with mock.patch('services.paca_receiver.board_reader.read_board_and_hand_over', look), \
                mock.patch('services.paca_receiver.board_reader.CHECK_EVERY_SECONDS', 0.01):
            board_reader = threading.Thread(target=board_reader_loop, daemon=True,
                                            args=(SettingsStay(self.cfg), self.store, self.board_events))
            board_reader.start()
            self.assertTrue(clearing.wait(20))
            self.handle(self.new_comment())     # Paca's own event for the board reader is lost here
            self.assertEqual((self.draft['status_id'], self.draft['assignee_ids']), (STATUS['Todo'], [CONDUCTOR]))
            self.assertEqual(found, [STATUS['Refinement']])
            go.set()
            board_reader.join(20)
        self.assertEqual((found, went_on), ([STATUS['Refinement'], STATUS['Todo']], [True]))

    def test_without_the_analyst_a_comment_leads_to_no_request(self):
        self.conf['accounts']['analyst'] = ''
        self.handle(self.new_comment())
        self.assertEqual((self.server.seen, self.sent(), self.board_events.qsize()), ([], [], 0))

    def test_comments_are_handled_in_their_order_and_an_error_with_one_does_not_end_that(self):
        comments = [self.new_comment(number) for number in (25, 26, 27)]
        with mock.patch('services.paca_receiver.comment_reader.start_by_comment',
                        side_effect=[None, KeyError('type'), None]) as start:
            self.handle(*comments)
        self.assertEqual(start.mock_calls, [mock.call(self.cfg, self.store, uid(120), uid(number))
                                            for number in (525, 526, 527)])
        self.assertIn(f"the check of the comment {uid(526)} ended with an error: KeyError('type')", self.log_text())

    def test_an_alert_that_raises_does_not_end_it_either(self):
        def notify(*args):
            self.server.instead, self.server.meanwhile = None, lambda: None
            raise RuntimeError('no luck')
        self.answer_writes_with(403, {'success': False, 'error': 'no'})
        self.notify = notify
        self.handle(self.new_comment(25), self.new_comment(26))
        self.assertIn(f"the comment {uid(525)} ended with an error: RuntimeError('no luck')", self.log_text())
        self.assertEqual(self.draft['status_id'], STATUS['Todo'])

    def test_a_start_and_a_comment_that_paca_refuses_lead_to_one_alert(self):
        self.answer_writes_with(403, {'success': False, 'error': 'no'})
        new_comment = self.new_comment()
        self.handle(new_comment)
        self.server.instead = None
        self.handle(new_comment)        # the same one again
        alert, = self.alerts
        self.assertIn(f'DEV-20: The comment {uid(525)} did not start it: the check "paca" failed (Paca\'s status 403)',
                      alert)
        self.assertEqual(([method for method, *_ in self.sent()], self.board_events.qsize()), (['PATCH'], 0))

    def test_a_refused_draft_is_told_on_the_draft_and_no_board_is_read(self):
        self.draft['assignee_ids'] = [DANA]
        self.handle(*[self.new_comment()] * 2)
        (method, path, told, _), = self.sent()
        self.assertEqual((method, path), ('POST', f'/tasks/{uid(120)}/activities/comments'))
        self.assertIn('the check "assignee" failed', told['content']['text'])
        self.assertEqual((self.alerts, self.board_events.qsize()), ([], 0))

    def test_an_unknown_start_has_the_board_read_also_when_the_telling_fails(self):
        self.server.lose = lambda handler: handler.answer(500, {'success': False, 'error': 'down'})
        with mock.patch('services.paca_receiver.comment_reader.tell_failed_start', side_effect=RuntimeError) as tell:
            self.handle(self.new_comment())
        self.assertEqual(tell.call_args.args[3].answer, {'result': 'unknown', 'http': 500})
        self.assertEqual(self.board_events.get(False), READ_AFTER_START)

    def test_a_full_queue_of_the_board_reader_is_in_the_log(self):
        self.board_events.put({})
        self.handle(self.new_comment())
        self.assertEqual(self.draft['status_id'], STATUS['Todo'])
        self.assertIn('1 board events wait already, this one is lost: {"event": "start_by_comment"', self.log_text())


if __name__ == '__main__':
    unittest.main()
