import os
import tempfile
import unittest
from unittest import mock

from shared.cao.token import cao_token

REFUSED = 'cao.token_env_file is open to group or others; it needs mode 0600'


class CaoTokenTest(unittest.TestCase):
    def setUp(self):
        file = tempfile.NamedTemporaryFile()
        self.addCleanup(file.close)
        self.path = file.name
        opened = mock.patch('shared.private_file.open', mock.mock_open(
            read_data=b'# of CAO\nOTHER=x\nCAO_AUTH_LOCAL_TOKEN="zq7"\n'), create=True)
        self.opened = opened.start()
        self.addCleanup(opened.stop)
        self.opened.return_value.fileno.return_value = file.fileno()     # the mode is that of a real file

    def token(self, mode=0o600, variable='', **settings):
        os.chmod(self.path, mode)
        with mock.patch.dict('os.environ', CAO_AUTH_LOCAL_TOKEN=variable):
            return cao_token({'cao': {'token_env_file': self.path, **settings}})

    def test_a_file_open_to_group_or_others_is_refused_before_it_is_read(self):
        for mode in (0o640, 0o604):
            with self.subTest(oct(mode)):
                with self.assertRaises(OSError) as refused:
                    self.token(mode)
                self.assertEqual(str(refused.exception), REFUSED)       # so neither the path nor what is in the file
                self.opened.return_value.read.assert_not_called()
        self.assertEqual(self.token(), 'zq7')

    def test_with_the_token_in_the_environment_the_file_is_not_opened(self):
        self.assertEqual(self.token(0o640, variable='from the environment'), 'from the environment')
        self.opened.assert_not_called()

    def test_without_a_file_there_is_no_token(self):
        self.assertEqual((self.token(token_env_file=''), self.token(token_env_file=self.path + '.gone')), ('', ''))


if __name__ == '__main__':
    unittest.main()
