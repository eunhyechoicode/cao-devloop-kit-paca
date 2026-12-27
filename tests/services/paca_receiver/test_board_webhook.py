"""services/paca_receiver/board_webhook.py: which webhooks of Paca are refused, and what becomes a board event."""
import unittest
from unittest import mock

from services.paca_receiver.board_webhook import check_webhook
from tests.helpers.paca import DANA, uid
from tests.helpers.receiver import ACCOUNT, COMMENT, SECRET, TASK, TEXT, body, sent, settings, signed


class CheckWebhookTest(unittest.TestCase):
    def decide(self, raw, headers=None, read=None):
        return check_webhook(settings('/srv'), SECRET.encode(), signed(raw) if headers is None else headers,
                             read or (lambda n: raw[:n]))

    def refused(self, status, word, *args, **more):
        got = self.decide(*args, **more)
        self.assertEqual((got[0], got[2]), (status, None), got)
        self.assertIn(word, got[1])

    def test_the_three_events_become_board_events_without_a_persons_text(self):
        board_event = {'task_id': TASK, 'task_alias': 'DEV-8', 'actor_id': ACCOUNT, 'actor': ACCOUNT}
        for event in ('task.created', 'task.updated'):
            self.assertEqual(self.decide(body(event)), (200, 'accepted', dict(board_event, event=event)))
        self.assertEqual(self.decide(body('task.comment.added'))[2], dict(
            board_event, event='task.comment.added', actor_id=DANA, actor=DANA, comment_id=COMMENT))

    def test_a_text_in_the_place_of_an_id_does_not_get_into_the_board_event(self):
        for text in (TEXT, {'text': TEXT}, 'a' * 101, 4711, '', None):
            raw = body('task.comment.added', data={'comment_id': text}, task_id=text, task_alias=text, actor_id=text,
                       actor={'id': text})
            self.assertEqual(self.decide(raw), (200, 'accepted', {
                'event': 'task.comment.added', 'task_id': None, 'task_alias': None, 'actor_id': None, 'actor': None,
                'comment_id': None}), text)
            self.assertEqual(self.decide(body('task.created', event=text)), (200, 'null is not used', None), text)

    def test_the_test_event_and_the_other_events_are_answered_and_dropped(self):
        for event in ('webhook.test', 'task.deleted', 'task.comment.updated', 'agent.session.started'):
            self.assertEqual(self.decide(body(event)), (200, f'"{event}" is not used', None))

    def test_a_size_over_the_limit_or_none_is_refused_before_anything_is_read(self):
        read = mock.Mock(side_effect=AssertionError('the body was read'))
        for length, status in (('5001', 413), ('', 411), ('-1', 411), ('9' * 5000, 411)):
            self.refused(status, '', b'', dict(signed(b''), **{'Content-Length': length}), read=read)
        self.refused(411, 'Content-Length', b'', {}, read=read)
        raw = body('task.created')
        raw += b' ' * (5000 - len(raw))
        self.assertEqual(self.decide(raw)[0], 200)   # the limit itself is allowed

    def test_a_missing_or_wrong_signature_is_refused_before_the_json(self):
        raw = body('task.created')
        right = signed(raw)['X-Paca-Signature']
        for value in (None, '', right[7:], right[:-1], 'sha256=', 'sha256=\xe9', signed(raw, 'other')['X-Paca-Signature'],
                      signed(raw + b' ')['X-Paca-Signature']):
            headers = dict(signed(raw), **{'X-Paca-Signature': value})
            self.refused(401, 'signature', raw, {k: v for k, v in headers.items() if v is not None})
        self.refused(401, 'signature', b'{no json', signed(b'{no json', 'other'))
        with mock.patch('hmac.compare_digest', return_value=False) as compare:  # in constant time
            self.refused(401, 'signature', raw)
        compare.assert_called_once()

    def test_a_signed_body_that_is_not_the_plugins(self):
        for raw in (b'{no json', b'\xff', b'[]', b'null', b'{}', body('task.created', actor='left out'),
                    body('task.created', actor=None), body('task.comment.added', data=None), body('left out')):
            self.refused(400, 'form', raw)

    def test_another_project(self):
        self.refused(403, 'project', body('task.created', project_id=uid(2)))
        self.refused(403, 'project', body('webhook.test', project_id=None))

    def test_a_sent_at_that_is_missing_or_too_old(self):
        for value in ('left out', None, '', 1766657472, 'today', sent(302), sent(302, '')):
            self.refused(400, 'sent_at', body('task.created', sent_at=value))
        for value in (sent(290), sent(decimals=''), sent(decimals='.5')):
            self.assertEqual(self.decide(body('task.created', sent_at=value))[0], 200, value)


if __name__ == '__main__':
    unittest.main()
