"""The texts of the kit call each command through bin/devloop, and only commands that exist: what the agents read, and
what the commands and programs print and say of themselves."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ('playbooks/*.md', 'agents/*.tmpl',
         'bin/devloop', 'commands/*.py', 'shared/**/*.py', 'services/**/*.py', 'setup/*.py',
         'workplace.json', 'tests/*.py', 'README.md', 'docs/*.md', 'docs/*.svg', 'paca-policies/README.md')
EXAMPLES = ('test_playbooks.py',)     # it has old forms on purpose
TEXTS = {str(path.relative_to(ROOT)): path.read_text(encoding='utf-8')
         for files in FILES for path in sorted(ROOT.glob(files)) if path.name not in EXAMPLES}
# The launcher's list, {name: group}, which test_launcher.py compares with the files.
COMMANDS = dict(line.split()[:2] for line in subprocess.run([sys.executable, ROOT / 'bin' / 'devloop'],
                                                            capture_output=True, text=True).stdout.splitlines())


def is_old(name):
    """commands/<name>.py says what the file of a command does. Any other name of that file is old, also with python
    before it. A file that is no command has its own name, and python may start it."""
    if re.fullmatch(r'commands/\w+\.py', name):
        return not (ROOT / name).exists()
    return COMMANDS.get(re.search(r'(<?[\w-]+>?)\.py$', name)[1]) == 'commands'


def old_forms(text):
    return [name for name in re.findall(r'(?:\bpython[\d.]* +)?[\w./<>-]+\.py\b', text) if is_old(name)]


def commands_named(text):
    """The word after each devloop, also where a string goes on in the next line; but not a role, a profile's title."""
    return re.findall(r"""\bdevloop +(?:['"]\n +f?['"])?(?!(?:conductor|developer|reviewer|filter)\b)([\w-]+)""", text)


class PlaybooksTest(unittest.TestCase):
    def test_no_command_is_called_by_its_file(self):
        self.assertEqual([(place, name) for place, text in TEXTS.items() for name in old_forms(text)], [])

    def test_each_command_that_is_named_exists(self):
        self.assertEqual([(place, name) for place, text in TEXTS.items() for name in commands_named(text)
                          if name not in COMMANDS], [])

    def test_what_is_an_old_form_and_what_names_a_command(self):
        self.assertEqual(old_forms('KIT/bin/story.py open, `story.py block`, commands/none.py, commands/story.py, '
                                   'KIT/bin/devloop story open, bin/clones.sh, python3 commands/story.py'),
                         ['KIT/bin/story.py', 'story.py', 'commands/none.py', 'python3 commands/story.py'])
        self.assertEqual(old_forms('paca-receiver/receiver.py, start_tool.py, python3 pr-watch/watch.py, '
                                   'python3 paca-analyst/build.py skill, bin/automerge_gate.py'), [])
        self.assertEqual(old_forms('python3 story.py, <br/>story.py'), ['python3 story.py', '<br/>story.py'])
        self.assertEqual(commands_named('# devloop filter\n`KIT/bin/devloop story open`, `devloop  story-check`'),
                         ['story', 'story-check'])
        self.assertEqual(commands_named("'run devloop '\n    f'stroy open'\n# devloop stroy"), ['stroy', 'stroy'])


if __name__ == '__main__':
    unittest.main()
