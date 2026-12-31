import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shared.kit_folder import KIT_FOLDER as ROOT
from shared.why_program_ended import FILE_VARIABLE, MAX_LINES, note_why_program_ended

# A program whose main() ends with the line `end`. The first line decides whether the note is around it.
WITH_NOTE = 'from shared.why_program_ended import note_why_program_ended as around'
WITHOUT_NOTE = 'around = lambda main: main'
PROGRAM = '''{first_line}
import os, signal, sys
def main():
    local = 'local' * 2
    {end}
main = around(main)
sys.exit(main())
'''
# Built here from pieces: no file of the kit holds a complete-looking key.
BEGIN, END = (f'-----{word} RSA PRIVATE KEY-----' for word in ('BEGIN', 'END'))
JWT_PART = 'eyJ' + 'A1b2' * 5


class WhyProgramEndedTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.note = self.folder / 'note'

    def run_program(self, first_line, end, **env):
        done = subprocess.run([sys.executable, '-c', PROGRAM.format(first_line=first_line, end=end)], cwd=self.folder,
                              env={'PYTHONPATH': str(ROOT), **env}, capture_output=True, text=True)
        return done.returncode, done.stdout, done.stderr

    def end_with(self, end, note=None):
        """The code and stderr of the program that ends so. They are the same without the note, not asked and asked."""
        plain = self.run_program(WITHOUT_NOTE, end)
        self.assertEqual(self.run_program(WITH_NOTE, end), plain)
        self.assertEqual(os.listdir(self.folder), [])       # not asked, it writes nothing
        self.assertEqual(self.run_program(WITH_NOTE, end, **{FILE_VARIABLE: str(note or self.note)}), plain)
        return plain[0], plain[2]

    def note_of(self, words):
        self.end_with(f'sys.exit({words!r})')
        note = self.note.read_text()
        self.note.unlink()
        return note

    def test_an_expected_end_leaves_its_words_for_the_owner_only(self):
        words = 'configuration_error:\n- é is wrong\n'
        self.assertEqual(self.end_with(f'sys.exit({words!r})'), (1, words + '\n'))
        self.assertEqual((self.note.read_text(), self.note.stat().st_mode & 0o777), (words, 0o600))

    def test_a_crash_leaves_its_traceback_without_the_values_of_local_variables(self):
        code, stderr = self.end_with("raise ValueError('why')")
        note = self.note.read_text()
        self.assertEqual((code, note.splitlines()[0]), (1, 'Traceback (most recent call last):'))
        self.assertTrue(note.endswith(', in main\n    raise ValueError(\'why\')\nValueError: why\n'), note)
        self.assertNotIn('locallocal', note)
        self.assertTrue(stderr.endswith(note.split('\n', 1)[1]))

    def test_a_long_end_leaves_its_last_lines(self):
        lines = [f'line {number}\n' for number in range(MAX_LINES + 3)]
        self.assertEqual(self.note_of(''.join(lines)), ''.join(lines[3:]))

    def test_a_line_with_a_secret_is_left_out(self):
        for secret in ('ghs_' + 'A' * 30, 'paca_' + '3f9a7c01' * 8, '.'.join((JWT_PART, JWT_PART, 'sig'))):
            with self.subTest(secret[:5]):
                self.assertEqual(self.note_of(f'before\nthe key {secret} is wrong\n/home/alice/x\n'),
                                 'before\n/home/alice/x\n')

    def test_a_private_key_is_left_out_from_its_begin_to_its_end(self):
        body = 'MIIEow\n' * (MAX_LINES + 5)     # its BEGIN is not in the last lines
        for name, text, note in (
                ('a block', f'before\nkey: {BEGIN}\n{body}{END}.\nafter', 'before\nafter\n'),
                ('one line', f'before\n{f"{BEGIN}\n{body}{END}"!r}\nafter', 'before\nafter\n'),
                ('two blocks', f'before\n{BEGIN}\n{body}{END}{BEGIN}\n{body}{END}\nafter', 'before\nafter\n'),
                ('no END', f'before\n{BEGIN}\n{body}', 'before\n')):
            with self.subTest(name):
                self.assertEqual(self.note_of(text), note)

    def test_only_the_checked_lines_are_ever_written(self):
        def main():
            sys.exit(f"the key ghs_{'A' * 30} is wrong\nafter")
        with mock.patch.dict(os.environ, {FILE_VARIABLE: str(self.note)}), \
                mock.patch('shared.why_program_ended.write_in_one_step') as write, self.assertRaises(SystemExit):
            note_why_program_ended(main)()
        write.assert_called_once_with(str(self.note), 'after\n', 0o600)
        self.assertEqual(os.listdir(self.folder), [])       # nor is anything written past write_in_one_step()

    def test_a_signal_or_an_end_without_words_leaves_no_note(self):
        for end, code in (('return', 0), ('sys.exit(0)', 0), ('sys.exit(3)', 3), ('raise KeyboardInterrupt', -2),
                          ('os.kill(os.getpid(), signal.SIGTERM)', -15)):
            with self.subTest(end):
                self.assertEqual(self.end_with(end)[0], code)
                self.assertFalse(self.note.exists())

    def test_a_note_that_cannot_be_written_changes_nothing(self):
        gone = self.folder / 'gone' / 'note'
        self.assertEqual(self.end_with("sys.exit('why')", gone), (1, 'why\n'))
        self.assertTrue(self.end_with("raise ValueError('why')", gone)[1].endswith('\nValueError: why\n'))
        self.assertEqual(self.end_with(r"sys.exit('no UTF-8: \udce9')"), (1, 'no UTF-8: \\udce9\n'))
        self.assertEqual(os.listdir(self.folder), [])


if __name__ == '__main__':
    unittest.main()
