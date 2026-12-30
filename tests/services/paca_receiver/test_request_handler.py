"""services/paca_receiver/request_handler.py: a request to another path is refused before its body is read, and the
timer of a connection is cancelled when the connection ends."""
import io
import unittest
from unittest import mock

from services.paca_receiver.request_handler import IncomingRequestHandler
from shared.connections import CONNECTION_TIMEOUT_SECONDS
from tests.helpers.receiver import signed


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
