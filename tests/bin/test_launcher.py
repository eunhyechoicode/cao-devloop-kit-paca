"""bin/devloop, which starts every command: what it hands on, how it ends, and what it says itself. The commands here
are stand-ins in a kit of their own; only the list is compared with the files of this kit."""
import ast
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from shared.kit_folder import KIT_FOLDER as ROOT
from shared.github.merge_decision import EXIT_CODES

LAUNCHER = ROOT / 'bin' / 'devloop'
# Says what it got and ends as END asks for.
STORY = '''import json, os, signal, sys
def main():
    print(json.dumps([sys.argv, sys.stdin.read()]))
    return eval(os.environ['END'])
'''
TESTED = '5.10.4'       # made up, as are the versions that run it
# Starts the launcher as if the Python that runs it had the version of the first argument.
AS_VERSION = '''import runpy, sys
sys.version_info = tuple(map(int, sys.argv[1].split('.')))
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name='__main__')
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
        self.tool_versions = kit / '.tool-versions'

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
        names['agents'] = ['analyst']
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
        for code in {*EXIT_CODES.values(), 2, 4, 10, 11, 12}:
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

    def start_as(self, version, *args):
        """As start(), with a made-up version of the running Python."""
        return self.start(version, self.launcher, *args, launcher='-c' + AS_VERSION)

    def test_an_older_python_stops_before_anything_is_started(self):
        self.tool_versions.write_text(f'python {TESTED}\n')
        for older in ('5.9.7', '4.12.7'):
            for args in ((), ('story',), ('team',), ('stories',)):
                with self.subTest(older, args=args):
                    code, out, err = self.start_as(older, *args)
                    self.assertEqual((code, out, err.count('\n')), (65, '', 1))
                    self.assertIn(f'this is Python {older}, and .tool-versions names {TESTED}.', err)

    def test_a_newer_python_is_warned_about_and_goes_on(self):
        self.tool_versions.write_text(f'python {TESTED}\n')
        for newer in ('5.11.0', '6.2.0'):
            with self.subTest(newer):
                code, out, err = self.start_as(newer, 'story', 'show')
                self.assertEqual((code, json.loads(out)), (0, [['devloop story', 'show'], 'one\ntwo']))
                self.assertEqual(err.count('\n'), 1)
                self.assertIn(f'warning: this is Python {newer}, and .tool-versions names {TESTED}.', err)

    def test_the_same_python_another_patch_or_no_version_to_read_says_nothing(self):
        said_nothing = 0, '[["devloop story"], "one\\ntwo"]\n', ''
        self.assertEqual(self.start_as('5.9.7', 'story'), said_nothing)     # there is no file
        for text in (b'', b'\xff\n'):
            self.tool_versions.write_bytes(text)
            self.assertEqual(self.start_as('5.9.7', 'story'), said_nothing)
        self.tool_versions.write_text(f'python {TESTED}\n')
        for version in (TESTED, '5.10.3', '5.10.12'):
            with self.subTest(version):
                self.assertEqual(self.start_as(version, 'story'), said_nothing)

    def test_an_old_python_can_read_the_launcher(self):
        """As far as ast can tell, which lets an f-string pass; else it ends with a syntax error and no message."""
        launcher = ast.parse(LAUNCHER.read_text(), feature_version=(3, 0))
        self.assertEqual([node.lineno for node in ast.walk(launcher) if isinstance(node, ast.JoinedStr)], [])


if __name__ == '__main__':
    unittest.main()
