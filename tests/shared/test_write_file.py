import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from shared.write_file import write_in_one_step


class WriteInOneStepTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.folder / 'record.json'

    def test_a_write_that_fails_changes_nothing_and_leaves_nothing(self):
        self.file.write_text('old')
        (self.folder / 'a folder').mkdir()
        for path, text in ((self.file, 'half \ud800'), (self.folder / 'a folder', 'new')):
            with self.subTest(path.name), self.assertRaises((UnicodeEncodeError, OSError)):
                write_in_one_step(path, text)
        self.assertEqual(self.file.read_text(), 'old')
        self.assertEqual(sorted(os.listdir(self.folder)), ['a folder', 'record.json'])

    def test_the_mode_is_the_one_of_a_new_file(self):
        self.addCleanup(os.umask, os.umask(0o027))
        for mode, found in (((), 0o640), ((0o600,), 0o600)):
            self.file.touch()
            self.file.chmod(0o666)
            write_in_one_step(self.file, 'é', *mode)
            self.assertEqual((self.file.stat().st_mode & 0o777, self.file.read_bytes()), (found, 'é'.encode()))

    def test_a_link_is_replaced_and_what_it_names_stays(self):
        (self.folder / 'far').write_text('far')
        self.file.symlink_to('far')
        write_in_one_step(self.file, 'new')
        self.assertEqual((self.file.is_symlink(), self.file.read_text()), (False, 'new'))
        self.assertEqual((self.folder / 'far').read_text(), 'far')

    def test_with_two_writers_at_once_each_reader_finds_a_whole_text(self):
        texts = ['a' * 9000, 'b' * 20]

        def write_and_read(text):
            for _ in range(200):
                write_in_one_step(self.file, text)
                self.assertIn(self.file.read_text(), texts)

        with ThreadPoolExecutor(2) as pool:
            list(pool.map(write_and_read, texts))
        self.assertEqual(os.listdir(self.folder), ['record.json'])


if __name__ == '__main__':
    unittest.main()
