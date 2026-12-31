import contextlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shared.cao.token import cao_token

REFUSED = ('cao.token_env_file cannot be read or is open to group or others; it needs mode 0600 and the user who runs '
           'the kit as its owner')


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

    def assert_refused(self, mode, **settings):
        with self.assertRaises(OSError) as refused:
            self.token(mode, **settings)
        self.assertEqual(str(refused.exception), REFUSED)       # so neither the path nor what is in the file

    def test_a_file_open_to_group_or_others_is_refused_before_it_is_read(self):
        for mode in (0o640, 0o604):
            with self.subTest(oct(mode)):
                self.assert_refused(mode)
                self.opened.return_value.read.assert_not_called()
        self.assertEqual(self.token(), 'zq7')

    def test_the_refusal_names_the_mode_whatever_the_path_and_the_reason(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder):
            Path('600').touch()
            self.assert_refused(0o640, token_env_file='600')
        self.opened.side_effect = PermissionError(13, 'Permission denied')      # as for the owner of such a file
        self.assert_refused(0o040)

    def test_a_line_ends_where_it_does_in_text_mode(self):
        for inside in '\u2028\x85\f\v':
            for end in ('\n', '\r', '\r\n'):
                with self.subTest(inside=inside, end=end):
                    self.opened.return_value.read.return_value = (
                        f'# example:{inside}CAO_AUTH_LOCAL_TOKEN=example{end}CAO_AUTH_LOCAL_TOKEN=actual').encode()
                    self.assertEqual(self.token(), 'actual')

    def test_with_the_token_in_the_environment_the_file_is_not_opened(self):
        self.assertEqual(self.token(0o640, variable='from the environment'), 'from the environment')
        self.opened.assert_not_called()

    def test_without_a_file_there_is_no_token(self):
        self.assertEqual((self.token(token_env_file=''), self.token(token_env_file=self.path + '.gone')), ('', ''))


if __name__ == '__main__':
    unittest.main()
