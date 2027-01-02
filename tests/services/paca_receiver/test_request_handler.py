"""services/paca_receiver/request_handler.py: a request to another path is refused before its body is read, a new
comment goes into two queues, and the timer of a connection is cancelled when the connection ends."""
import io
import queue
import unittest
from unittest import mock

from services.paca_receiver.request_handler import IncomingRequestHandler
from shared.connections import CONNECTION_TIMEOUT_SECONDS
from tests.helpers.receiver import COMMENT, SECRET, SettingsStay, body, settings, signed


class IncomingRequestHandlerTest(unittest.TestCase):
    def test_another_path_is_refused_before_the_body_is_read(self):
        handler = object.__new__(IncomingRequestHandler)     # without a socket
        handler.headers, handler.rfile, handler.reply = signed(b'{}'), mock.Mock(), mock.Mock()
        handler.rfile.read.side_effect = AssertionError('the body was read')
        handler.server = mock.Mock(webhook_path='/paca', start_path='/paca/start', start_secret=None)
        for handler.path in ('/other', '/paca/start'):
            handler.do_POST()
            handler.reply.assert_called_once_with(404, 'another path')
            handler.reply.reset_mock()

    def receive(self, event, board_events, new_comments):
        """A webhook finds so many events in the two queues, which take 2 and 3. Returns the reply, and what each
        queue got."""
        handler, raw, queues = object.__new__(IncomingRequestHandler), body(event), (queue.Queue(2), queue.Queue(3))
        for waiting, count in zip(queues, (board_events, new_comments)):
            for _ in range(count):
                waiting.put('old')
        handler.headers, handler.rfile, handler.reply = signed(raw), io.BytesIO(raw), mock.Mock()
        handler.server = mock.Mock(webhook_secret=SECRET.encode(), settings_reader=SettingsStay(settings('/nowhere')),
                                   board_events=queues[0], new_comments=queues[1])
        handler.receive_board_webhook()
        return *handler.reply.call_args.args, *([x['event'] for x in waiting.queue if x != 'old'] for waiting in queues)

    def test_a_new_comment_goes_into_both_queues_each_for_itself(self):
        comment = 'task.comment.added'
        self.assertEqual(self.receive(comment, 1, 2), (200, 'accepted', [comment], [comment]))
        self.assertEqual(self.receive('task.updated', 1, 3), (200, 'accepted', ['task.updated'], []))
        for counts, lost, *got in (((2, 2), '2 board events wait already', [], [comment]),
                                   ((1, 3), '3 new comments wait already', [comment], []),
                                   ((2, 3), '2 board events wait already and 3 new comments wait already', [], [])):
            status, reason, *found = self.receive(comment, *counts)
            self.assertEqual((status, found), (503, got))
            self.assertTrue(reason.startswith(f'{lost}, this one is lost: {{"event": "{comment}"'), reason)
            self.assertIn(COMMENT, reason)

    def test_the_timer_is_cancelled_when_the_connection_ends(self):
        for name, handshake in (('without a request', None), ('with an error', OSError('no TLS'))):
            with self.subTest(name), mock.patch('threading.Timer') as timer:
                handler = object.__new__(IncomingRequestHandler)
                handler.connection, handler.rfile, handler.server = mock.Mock(), io.BytesIO(), mock.Mock()
                handler.connection.do_handshake.side_effect = handshake
                handler.handle()
                self.assertEqual(timer.mock_calls, [mock.call(CONNECTION_TIMEOUT_SECONDS, handler.hang_up),
                                                    mock.call().start(), mock.call().cancel()])


if __name__ == '__main__':
    unittest.main()
