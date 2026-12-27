"""The texts of the kit call each command through bin/devloop, and only commands that exist: what the agents read, and
what the commands and programs print and say of themselves."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ('agents/playbooks/*.md', 'agents/profiles/*.tmpl',
         'bin/devloop', 'commands/*.py', 'shared/**/*.py', 'services/**/*.py', 'setup/*.py',
         'workplace.json', 'tests/*.py', 'README.md', 'AGENTS.md', 'docs/*.md', 'docs/*.svg',
         'setup/paca_policies/README.md')
EXAMPLES = ('test_playbooks.py', 'test_installed_profiles.py')     # they have old forms on purpose
TEXTS = {str(path.relative_to(ROOT)): path.read_text(encoding='utf-8')
         for files in FILES for path in sorted(ROOT.glob(files)) if path.name not in EXAMPLES}
# The launcher's list, {name: group}, which test_launcher.py compares with the files.
COMMANDS = dict(line.split()[:2] for line in subprocess.run([sys.executable, ROOT / 'bin' / 'devloop'],
                                                            capture_output=True, text=True).stdout.splitlines())
# The folders that are gone. state/paca-receiver/ and ~/.config/systemd/ are others; before an update the old start.sh
# stops what it started; tick_supervisor.sh is of the other project.
OLD_PLACE = r'(?<!state/)(?<!\.config/)\b(?:paca-receiver|pr-watch|systemd)/(?!start\.sh stop|tick_)[\w.-]*'
OLD_STOPS = {'README.md': 2, 'docs/guide-ko.md': 2}     # before the update each of the two programs is stopped once


def is_old(name):
    """commands/<name>.py says what the file of a command does, and so do the files of services/ and setup/. Any other
    name of a file that the launcher starts is old, and so is a start with python. Python may start other files."""
    if re.fullmatch(r'(?:commands|services|setup)/[\w/]+\.py', name):
        return not (ROOT / name).exists()
    return bool(re.search(r'\b(?:services|setup)/', name)) or re.search(r'(<?[\w-]+>?)\.py$', name)[1] in COMMANDS


def old_forms(text):
    return (re.findall(OLD_PLACE, text)
            + [name for name in re.findall(r'(?:\bpython[\d.]* +)?[\w./<>-]+\.py\b', text) if is_old(name)])


def commands_named(text):
    """The word after each devloop, also where a string goes on in the next line; but not a role, a profile's title."""
    return re.findall(r"""\bdevloop +(?:['"]\n +f?['"])?(?!(?:conductor|developer|reviewer|filter)\b)([\w-]+)""", text)


class PlaybooksTest(unittest.TestCase):
    def test_no_command_is_called_by_its_file(self):
        self.assertEqual([(place, name) for place, text in TEXTS.items() for name in old_forms(text)], [])
        stops = {place: len(re.findall(r'(?:paca-receiver|pr-watch)/start\.sh stop', text))
                 for place, text in TEXTS.items()}
        self.assertEqual({place: count for place, count in stops.items() if count}, OLD_STOPS)

    def test_each_command_that_is_named_exists(self):
        self.assertEqual([(place, name) for place, text in TEXTS.items() for name in commands_named(text)
                          if name not in COMMANDS], [])

    def test_what_is_an_old_form_and_what_names_a_command(self):
        self.assertEqual(old_forms('KIT/bin/story.py open, `story.py block`, commands/none.py, commands/story.py, '
                                   'KIT/bin/devloop story open, bin/clones.sh, python3 commands/story.py'),
                         ['KIT/bin/story.py', 'story.py', 'commands/none.py', 'python3 commands/story.py'])
        self.assertEqual(old_forms('paca-receiver/receiver.py, `systemd/`, KIT/pr-watch/start.sh, '
                                   'python3 services/pr_watch/watch.py, check.py, services/none.py'),
                         ['paca-receiver/receiver.py', 'systemd/', 'pr-watch/start.sh',
                          'python3 services/pr_watch/watch.py', 'check.py', 'services/none.py'])
        self.assertEqual(old_forms('services/pr_watch/watch.py, setup/check.py, start_tool.py, pr-watch/start.sh stop, '
                                   'state/paca-receiver/log.md, ~/.config/systemd/user/, devloop-paca-receiver, '
                                   'python3 paca-analyst/build.py skill, bin/automerge_gate.py'), [])
        self.assertEqual(old_forms('python3 story.py, <br/>story.py'), ['python3 story.py', '<br/>story.py'])
        self.assertEqual(commands_named('# devloop filter\n`KIT/bin/devloop story open`, `devloop  story-check`'),
                         ['story', 'story-check'])
        self.assertEqual(commands_named("'run devloop '\n    f'stroy open'\n# devloop stroy"), ['stroy', 'stroy'])


if __name__ == '__main__':
    unittest.main()
