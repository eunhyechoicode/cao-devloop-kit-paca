import os
import tempfile
import unittest
from unittest import mock

from shared.private_file import read_private


class ReadPrivateTest(unittest.TestCase):
    def test_a_file_open_to_group_or_others_is_refused_before_it_is_read(self):
        with tempfile.NamedTemporaryFile() as file, \
                mock.patch('shared.private_file.open', mock.mock_open(read_data=b'a key\n'), create=True) as opened:
            opened.return_value.fileno.return_value = file.fileno()     # the mode is that of a real file
            for mode in (0o640, 0o604):
                with self.subTest(oct(mode)):
                    os.chmod(file.name, mode)
                    with self.assertRaisesRegex(OSError, 'needs mode 0600'):
                        read_private(file.name)
                    opened.return_value.read.assert_not_called()
            os.chmod(file.name, 0o600)
            self.assertEqual(read_private(file.name), b'a key')


if __name__ == '__main__':
    unittest.main()
