"""bin/devloop, which starts every command: what it hands on, how it ends, and what it says itself. The commands here
are stand-ins in a kit of their own; only the list is compared with the files of this kit."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from commands.merge_gate import EXIT  # noqa: E402

LAUNCHER = ROOT / 'bin' / 'devloop'
# Says what it got and ends as END asks for.
STORY = '''import json, os, signal, sys
def main():
    print(json.dumps([sys.argv, sys.stdin.read()]))
    return eval(os.environ['END'])
'''


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        kit = Path(self.folder, 'kit')
        for name, text in (('bin/devloop', LAUNCHER.read_text()), ('commands/__init__.py', ''),
                           ('commands/story.py', STORY), ('commands/team.py', 'raise RuntimeError("broken")\n')):
            (kit / name).parent.mkdir(parents=True, exist_ok=True)
            (kit / name).write_text(text)
        self.launcher = kit / 'bin' / 'devloop'

    def start(self, *args, launcher=None, end='None', **how):
        """(exit code, standard output, standard error) of a start from another folder, with an empty PATH."""
        how = {'stdout': subprocess.PIPE, 'input': 'one\ntwo', **how}
        done = subprocess.run([sys.executable, launcher or self.launcher, *args], cwd=self.folder, text=True,
                              stderr=subprocess.PIPE, env={'PATH': '', 'END': end}, **how)
        return done.returncode, done.stdout, done.stderr

    def test_without_a_name_it_lists_what_can_be_started(self):
        code, listed, err = self.start(launcher=LAUNCHER)
        self.assertEqual((code, err), (0, ''))
        names = {group: [path.stem for path in (ROOT / group).glob('[!_]*.py')] for group in ('commands', 'setup')}
        names['services'] = [path.parent.name for path in (ROOT / 'services').glob('*/start.sh')]
        self.assertEqual([line.split()[:2] for line in listed.splitlines()],
                         [[name, group] for group in sorted(names) for name in sorted(names[group])])
        self.assertEqual([line for line in listed.splitlines() if len(line.split()) < 4], [])
        self.assertEqual(self.start(), (0, listed, ''))     # also with a broken command in the folder

    def test_an_unknown_name_is_one_line_with_the_known_ones(self):
        names = [line.split()[0] for line in self.start()[1].splitlines()]
        for name in ('stories', 'story' + '.py', '__init__', '../commands/story', '--help', 'two\nlines', ''):
            with self.subTest(name):
                code, out, err = self.start(name, 'show')
                self.assertEqual((code, out, err.count('\n')), (64, '', 1))
                self.assertIn(repr(name), err)
                self.assertTrue(err.endswith(f": {', '.join(names)}\n"), err)

    def test_a_broken_command_stops_no_other(self):
        code, out, err = self.start('team')
        self.assertEqual((code, out, err.splitlines()[-1]), (1, '', 'RuntimeError: broken'))
        self.assertEqual(self.start('story')[0], 0)

    def test_a_command_gets_its_arguments_and_the_input(self):
        args = ['show', 'two words', "it's", '"so"', '--why=$HOME *', '', '--', 'back\\slash']
        code, out, err = self.start('story', *args)
        self.assertEqual((code, json.loads(out), err), (0, [['devloop story', *args], 'one\ntwo'], ''))

    def test_it_ends_as_the_command_does(self):
        for code in {*EXIT.values(), 2, 4, 10, 11, 12}:
            with self.subTest(code):
                self.assertEqual(self.start('story', end=f'sys.exit({code})')[::2], (code, ''))
        self.assertEqual(self.start('story', end='5')[::2], (5, ''))       # a code that main() gives back
        self.assertEqual(self.start('story', end='sys.exit("REFUSED x\\nhint: y")')[::2], (1, 'REFUSED x\nhint: y\n'))
        for end, code, last in (('1 / 0', 1, 'ZeroDivisionError: division by zero'),
                                ('signal.default_int_handler(2, None)', -signal.SIGINT, 'KeyboardInterrupt')):
            with self.subTest(end):
                found, _, err = self.start('story', end=end)
                self.assertEqual((found, err.splitlines()[-1]), (code, last))

    def test_a_closed_pipe_ends_it_as_python_ends_any_program(self):
        reads, writes = os.pipe()
        os.close(reads)
        with open(writes, 'w') as closed:
            code, _, err = self.start('story', stdout=closed)
        self.assertEqual((code, err.splitlines()[-1]), (120, 'BrokenPipeError: [Errno 32] Broken pipe'))

    def test_through_a_link_from_another_folder(self):
        link = Path(self.folder, 'devloop')
        link.symlink_to(self.launcher)
        self.assertEqual(self.start('story', launcher=link), self.start('story'))


if __name__ == '__main__':
    unittest.main()
