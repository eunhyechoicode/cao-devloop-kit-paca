"""Each command and each program starts in a process of its own from another folder and finds what it imports, and each
test file runs alone. Nothing is reached or launched: the settings are the empty ones, and so is PATH."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from shared.kit_folder import KIT_FOLDER as ROOT
from shared.team.roles import TeamRole

LAUNCHER = ROOT / 'bin' / 'devloop'
# The arguments of a start, and the words that come after all imports that it reaches. Most commands refuse the word x
# when all is imported. These here have an import inside a function, which that does not reach, or take x for a file.
# merge_gate has more of them, which it reaches only with an answer of GitHub: test_imports.py asks for their names.
STARTS = {
    'agentsview': (['x'], 'FAILED this look is not permitted, '),
    'leak_check': (['x'], 'HIT unreadable x'),
    'merge_gate': (['--story', 'K-1'], 'github_app.app_id'),
    'paca_mcp': ([], 'not set: paca.url'),
    'story': (['merged', '--story', 'K-1'], 'github_app.app_id'),
    'story_doc': (['check', '--story', 'K-1', '--into', '.'], 'MISSING doc-tasks/K-1-s/README.md'),
    'verdict': (['task', '--stage', 'review', '--task', 'K-2', '--story', 'K-1', '--head', 'a' * 40, '--report',
                 'report.md', '--verdict', 'PASS'], 'github_app.app_id'),    # after the report is kept
    'workplace': (['render', str(ROOT / 'agents' / 'profiles' / 'devloop-conductor.md.tmpl'), 'out.md', '--role',
                   'devloop-conductor'], 'RENDERED out.md'),
}
# These read no settings. The others that are not above need these arguments to come as far as that.
WITHOUT_SETTINGS = {'analyst', 'analyst_clone', 'leak_check', 'repackage', 'story_check'}
TO_THE_SETTINGS = {'agent_tools': ['show', '--role', 'devloop-conductor'], 'check': [], 'clearing': ['notes'],
                   'connections': [], 'gh_app': ['whoami'], 'paca_receiver': [], 'pr_watch': ['once'], 'team': ['ids']}
# Each file that has a test, whatever its name is and wherever it stands, by the name of its module.
TEST_FILES = sorted('.'.join(path.relative_to(ROOT).with_suffix('').parts) for path in ROOT.glob('tests/**/*.py')
                    if re.search(r'^ +def test_', path.read_text(encoding='utf-8'), re.M))


def programs():
    """What starts each command and each program, as words for python3: test_launcher.py compares the
    list with the files."""
    return [[LAUNCHER, line.split()[0]] for line in output_of([LAUNCHER]).splitlines()]


def output_of(args, **how):
    done = subprocess.run([sys.executable, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, **how)
    return done.stdout


class StartTest(unittest.TestCase):
    def test_each_command_finds_what_it_imports(self):
        kit = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, kit)
        shutil.copy(ROOT / 'workplace.toml', kit)
        os.makedirs(os.path.join(kit, 'state', 'stories'))
        os.mkdir(os.path.join(kit, '.git'))
        for name, text in (('report.md', 'A report.'), ('state/stories/K-1.json', json.dumps(
                {'story': 'K-1', 'story_id': 'x', 'summary': 's', 'state': 'pr', 'pr': 7, 'tasks': [{'key': 'K-2'}]}))):
            Path(kit, name).write_text(text)

        def start(program):
            args, words = STARTS.get(program[-1], (['x'], ' '.join(['usage:', program[0].name, *program[1:]])))
            return words, output_of([*program, *args], cwd=kit, env={'DEVLOOP_KIT': kit, 'HOME': kit, 'PATH': ''})
        with ThreadPoolExecutor() as pool:
            for program, (words, output) in zip(programs(), pool.map(start, programs())):
                with self.subTest(program):
                    self.assertIn(words, output)
        args = [arg.replace('K-2', 'K-3') for arg in STARTS['verdict'][0]]
        self.assertIn('NO_TASK K-3 in K-1', output_of([LAUNCHER, 'verdict', *args], cwd=kit, env={
            'DEVLOOP_KIT': kit, 'HOME': kit, 'PATH': ''}))
        with self.subTest('clones.sh'):     # the settings name no clone, so it makes none and asks GitHub nothing
            done = subprocess.run([ROOT / 'setup' / 'clones.sh'], cwd=kit, capture_output=True, text=True, env={
                'DEVLOOP_KIT': kit, 'HOME': kit, 'PATH': os.environ['PATH'], 'DEVLOOP_GIT_EMAIL': 'x'})
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, ''.join(
                f'SKIP {role}: clones.{role} is empty\n' for role in TeamRole), ''))
        Path(kit, 'workplace.local.toml').write_text('[clones]\nfilter_hard = "/x"\n')
        reads = [program for program in programs() if program[-1] not in WITHOUT_SETTINGS]

        def with_an_old_name(program):
            args = TO_THE_SETTINGS[program[-1]] if program[-1] in TO_THE_SETTINGS else STARTS[program[-1]][0]
            return output_of([*program, *args], cwd=kit, env={'DEVLOOP_KIT': kit, 'HOME': kit, 'PATH': ''})
        with ThreadPoolExecutor() as pool:
            for program, output in zip(reads, pool.map(with_an_old_name, reads)):
                with self.subTest(program, settings='an old name'):
                    self.assertIn('- clones.filter_hard is from an older kit: use clones.devloop-filter-hard; ', output)
                    self.assertEqual(output.count('\n'), 3)

    def test_bin_holds_only_the_launcher(self):
        self.assertEqual({path.name for path in (ROOT / 'bin').iterdir()} - {'__pycache__', '.DS_Store'}, {'devloop'})

    def test_each_test_file_runs_alone(self):
        def load(name):
            return output_of(['-m', 'unittest', name, '-k', 'no test has this name'], cwd=ROOT)
        with ThreadPoolExecutor() as pool:
            for name, output in zip(TEST_FILES, pool.map(load, TEST_FILES)):
                with self.subTest(name):
                    self.assertIn('Ran 0 tests', output)

    def test_the_command_of_the_workflow_loads_each_test_file(self):
        """The loader says nothing of a folder without an __init__.py or of a name that it does not take."""
        workflow = (ROOT / '.github' / 'workflows' / 'test.yml').read_text(encoding='utf-8')
        (start, top), = re.findall(r'run: python3 -m unittest discover -s (\S+) -t (\S+)\n', workflow)

        def modules(tests):
            for test in tests:
                yield from modules(test) if isinstance(test, unittest.TestSuite) else [type(test).__module__]
        loaded = unittest.TestLoader().discover(str(ROOT / start), top_level_dir=str(ROOT / top))
        self.assertEqual(sorted(set(modules(loaded))), TEST_FILES)


if __name__ == '__main__':
    unittest.main()
