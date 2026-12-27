"""The playbooks and the profiles call each command through bin/devloop, and only commands that exist."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXTS = {path.name: path.read_text(encoding='utf-8')
         for path in [*(ROOT / 'playbooks').glob('*.md'), *(ROOT / 'agents').glob('*.tmpl')]}


def old_forms(text):
    """Each Python file that is named, but for commands/<name>.py: that says what the file of a command does."""
    return [name for name in re.findall(r'(?:\bpython[\d.]* +)?[\w./<>-]+\.py\b', text)
            if not (re.fullmatch(r'commands/\w+\.py', name) and (ROOT / name).exists())]


def commands_named(text):
    """The word after each devloop, but not in the title of a profile: `# devloop reviewer` names the role."""
    return re.findall(r'(?m)(?<!^# )(?<!^description: )\bdevloop +([\w-]+)', text)


class PlaybooksTest(unittest.TestCase):
    def test_no_command_is_called_by_its_file(self):
        self.assertEqual([(place, name) for place, text in TEXTS.items() for name in old_forms(text)], [])

    def test_each_command_that_is_named_exists(self):
        """In the launcher's list, which test_launcher.py compares with the files of commands/."""
        listed = subprocess.run([sys.executable, ROOT / 'bin' / 'devloop'], capture_output=True, text=True).stdout
        known = [line.split()[0] for line in listed.splitlines()]
        self.assertEqual([(place, name) for place, text in TEXTS.items() for name in commands_named(text)
                          if name not in known], [])

    def test_what_is_an_old_form_and_what_names_a_command(self):
        self.assertEqual(old_forms('KIT/bin/story.py open, `story.py block`, commands/none.py, commands/story.py, '
                                   'KIT/bin/devloop story open, bin/clones.sh, python3 commands/story.py'),
                         ['KIT/bin/story.py', 'story.py', 'commands/none.py', 'python3 commands/story.py'])
        self.assertEqual(commands_named('# devloop filter\n`KIT/bin/devloop story open`, `devloop  story-check`'),
                         ['story', 'story-check'])


if __name__ == '__main__':
    unittest.main()
