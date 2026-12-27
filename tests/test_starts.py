"""Each command and each program starts in a process of its own from another folder and finds what it imports, and each
test file runs alone. Nothing is reached or launched: the settings are the empty ones, and so is PATH."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ('bin', 'paca-receiver', 'pr-watch')
# The arguments of a start, and the words that come after all imports that it reaches. Most commands refuse the word x
# when all is imported. These here have an import inside a function, which that does not reach, or take x for a file.
# merge_gate.py has more of them, which it reaches only with an answer of GitHub: test_imports.py asks for their names.
STARTS = {
    'leak_check.py': (['x'], 'HIT unreadable x'),
    'merge_gate.py': (['--story', 'K-1'], 'github_app.app_id'),
    'paca_mcp.py': ([], 'not set: paca.url'),
    'story.py': (['merged', '--story', 'K-1'], 'github_app.app_id'),
    'story_doc.py': (['check', '--story', 'K-1', '--into', '.'], 'MISSING doc-tasks/K-1-s/README.md'),
    'verdict.py': (['task', '--stage', 'review', '--task', 'K-2', '--story', 'K-1', '--head', 'a' * 40, '--report',
                    'report.md', '--verdict', 'PASS'], 'NO_TASK K-2 in K-1'),
    'workplace.py': (['render', str(ROOT / 'agents' / 'devloop_conductor.md.tmpl'), 'out.md', '--role', 'conductor'],
                     'RENDERED out.md'),
}


def commands():
    return [path for folder in FOLDERS for path in sorted((ROOT / folder).rglob('*.py'))
            if "\nif __name__ == '__main__':" in path.read_text(encoding='utf-8')]


def output_of(args, **how):
    done = subprocess.run([sys.executable, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, **how)
    return done.stdout


class StartTest(unittest.TestCase):
    def test_each_command_finds_what_it_imports(self):
        kit = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, kit)
        shutil.copy(ROOT / 'workplace.json', kit)
        os.makedirs(os.path.join(kit, 'state', 'stories'))
        os.mkdir(os.path.join(kit, '.git'))
        for name, text in (('report.md', 'A report.'), ('state/stories/K-1.json', json.dumps(
                {'story': 'K-1', 'story_id': 'x', 'summary': 's', 'state': 'pr', 'pr': 7, 'tasks': []}))):
            Path(kit, name).write_text(text)

        def start(command):
            args, words = STARTS.get(command.name, (['x'], f'usage: {command.name}'))
            return words, output_of([str(command), *args], cwd=kit, env={'DEVLOOP_KIT': kit, 'HOME': kit, 'PATH': ''})
        with ThreadPoolExecutor() as pool:
            for command, (words, output) in zip(commands(), pool.map(start, commands())):
                with self.subTest(command.name):
                    self.assertIn(words, output)

    def test_bin_holds_only_what_a_person_or_an_agent_calls(self):
        """Each file there is a command that is started above, also when another file imports it too. clones.sh is not
        started: it would ask GitHub and make clones."""
        files = {path for path in (ROOT / 'bin').iterdir() if path.name not in ('__pycache__', '.DS_Store')}
        self.assertEqual(files - set(commands()), {ROOT / 'bin' / 'clones.sh'})
        self.assertEqual([path.name for path in files if not path.read_text(encoding='utf-8').startswith('#!')], [])

    def test_each_test_file_runs_alone(self):
        files = sorted(path.name for path in (ROOT / 'tests').glob('test_*.py'))

        def load(name):
            return output_of(['-m', 'unittest', f'tests/{name}', '-k', 'no test has this name'], cwd=ROOT)
        with ThreadPoolExecutor() as pool:
            for name, output in zip(files, pool.map(load, files)):
                with self.subTest(name):
                    self.assertIn('Ran 0 tests', output)


if __name__ == '__main__':
    unittest.main()
