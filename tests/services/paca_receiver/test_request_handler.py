"""services/paca_receiver/request_handler.py: a request to another path is refused before its body is read."""
import unittest
from unittest import mock

from services.paca_receiver.request_handler import IncomingRequestHandler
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


if __name__ == '__main__':
    unittest.main()
