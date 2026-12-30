"""The texts of the kit call each command through bin/devloop, and only commands that exist: what the agents read, and
what the commands and programs print and say of themselves."""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from shared.kit_folder import KIT_FOLDER as ROOT

FILES = ('agents/playbooks/*.md', 'agents/profiles/*.tmpl',
         'bin/devloop', 'commands/*.py', 'shared/**/*.py', 'services/**/*.py', 'setup/*.py',
         'workplace.toml', 'tests/**/*.py', 'README.md', 'AGENTS.md', 'docs/*.md', 'docs/*.svg',
         'setup/paca_policies/README.md')
EXAMPLES = ('test_playbooks.py', 'test_installed_profiles.py')     # they have old forms on purpose
TEXTS = {str(path.relative_to(ROOT)): path.read_text(encoding='utf-8')
         for files in FILES for path in sorted(ROOT.glob(files)) if path.name not in EXAMPLES}
# The launcher's list, {name: group}, which test_launcher.py compares with the files.
COMMANDS = dict(line.split()[:2] for line in subprocess.run([sys.executable, ROOT / 'bin' / 'devloop'],
                                                            capture_output=True, text=True).stdout.splitlines())
# The places that are gone. state/devloop-paca-receiver/, state/paca-policies/ and ~/.config/systemd/ are others; before
# an update the old start.sh stops what it started; tick_supervisor.sh is of the other project. The playbooks stand in
# agents/ now, and the templates of the profiles one folder deeper than before. The last one is the command for the
# tests without the folder that they import from.
OLD_PLACE = (r'(?<!state/)(?<!devloop-)(?<!\.config/)\b(?:paca-receiver|paca-policies|paca-analyst|pr-watch|systemd)/'
             r'(?!start\.sh stop|tick_)[\w.-]*'
             r'|(?<!agents/)\bplaybooks/[\w.*-]*|\bbin/clones\.sh|\bagents/[^/\s]+\.md\.tmpl'
             r'|discover -s tests(?!\S* -t \.)')
OLD_STOPS = {'README.md': 2, 'docs/guide-ko.md': 2}     # before the update each of the two programs is stopped once
# The settings were JSON once. The backup that the converter leaves, which ends in .old, has its right name.
OLD_SETTINGS = re.compile(r'workplace(?:\.local)?(?:\.example)?\.json(?!\.old)')
NAME_OLD_SETTINGS = {
    '.gitignore': 'an old file that is still there holds the values of an install',
    'commands/workplace.py': 'its help says which old file `convert` reads',
    'setup/update/convert_settings.py': 'the converter reads the old files',
    'shared/settings.py': 'it stops when only the old files are there',
    'shared/settings_check.py': 'the check names one that is left over',
    'tests/commands/test_workplace.py': 'the test of the converter',
    'tests/shared/test_settings.py': 'the test of the stop'}
# What a person may still have at the root of the kit after an update: the two old files and the backup.
LEFT_OVER = {f'workplace.{end}' for end in ('json', 'local.json', 'local.json.old')}


def is_old(name):
    """commands/<name>.py says what the file of a command does, and so do the files of services/, setup/ and shared/.
    Any other name of a file that the launcher starts is old, and so is a start with python. Python may start other
    files. A file in tests/ is old when it does not stand there."""
    if test := re.search(r'\btests/[\w/]+\.py$', name):
        return not (ROOT / test[0]).exists()
    if re.fullmatch(r'(?:commands|services|setup|shared)/[\w/]+\.py', name):
        return not (ROOT / name).exists()
    return bool(re.search(r'\b(?:services|setup)/', name)) or re.search(r'(<?[\w-]+>?)\.py$', name)[1] in COMMANDS


def old_forms(text):
    return (re.findall(OLD_PLACE, text)
            + [name for name in re.findall(r'(?:\bpython[\d.]* +)?[\w./<>-]+\.py\b', text) if is_old(name)]
            # A test file named as a module, as python3 -m unittest takes it.
            + [name for name in re.findall(r'\btests(?:\.\w+)*?\.test_\w+', text)
               if not (ROOT / f"{name.replace('.', '/')}.py").exists()])


def commands_named(text):
    """The word after each devloop, also where a string goes on in the next line; but not a role, a profile's title."""
    return re.findall(r"""\bdevloop +(?:['"]\n +f?['"])?(?!(?:conductor|developer|reviewer|filter)\b)([\w-]+)""", text)


def files_with_old_settings(folder):
    """The files of the folder that name an old settings file, also in their own name. One that is LEFT_OVER counts only
    when git tracks it."""
    def listed(*which):
        return set(subprocess.run(['git', 'ls-files', '-z', *which], cwd=folder, capture_output=True, text=True,
                                  check=True).stdout.split('\0'))
    names = listed('--cached') | listed('--others', '--exclude-standard') - LEFT_OVER
    return {name for name in names if (folder / name).is_file() and OLD_SETTINGS.search(
        f"{name} {(folder / name).read_text(encoding='utf-8', errors='replace')}")}


class PlaybooksTest(unittest.TestCase):
    def test_no_command_is_called_by_its_file(self):
        self.assertEqual([(place, name) for place, text in TEXTS.items() for name in old_forms(text)], [])
        stops = {place: len(re.findall(r'(?:paca-receiver|pr-watch)/start\.sh stop', text))
                 for place, text in TEXTS.items()}
        self.assertEqual({place: count for place, count in stops.items() if count}, OLD_STOPS)

    def test_each_command_that_is_named_exists(self):
        self.assertEqual([(place, name) for place, text in TEXTS.items() for name in commands_named(text)
                          if name not in COMMANDS], [])

    def test_the_old_settings_files_are_named_only_on_purpose(self):
        self.assertEqual(files_with_old_settings(ROOT), set(NAME_OLD_SETTINGS))

    def test_an_old_settings_file_that_is_left_over_is_no_old_name(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        subprocess.run(['git', 'init', '-q'], cwd=folder, check=True)
        (folder / 'docs').mkdir()
        old = 'workplace.' + 'json'     # in two parts, because this file is read too
        documents = {'docs/설정.md', f'docs/{old}'}
        for name in LEFT_OVER | documents:
            (folder / name).write_text(f'Put it into {old}.', encoding='utf-8')
        self.assertEqual(files_with_old_settings(folder), documents)
        subprocess.run(['git', 'add', *LEFT_OVER], cwd=folder, check=True)
        self.assertEqual(files_with_old_settings(folder), documents | LEFT_OVER)

    def test_what_is_an_old_form_and_what_names_a_command(self):
        self.assertEqual(old_forms('KIT/bin/story.py open, `story.py block`, commands/none.py, commands/story.py, '
                                   'KIT/bin/devloop story open, setup/clones.sh, python3 commands/story.py'),
                         ['KIT/bin/story.py', 'story.py', 'commands/none.py', 'python3 commands/story.py'])
        self.assertEqual(old_forms('paca-receiver/receiver.py, `systemd/`, KIT/pr-watch/start.sh, '
                                   'python3 services/pr_watch/watch.py, check.py, services/none.py, '
                                   'shared/none.py'),
                         ['paca-receiver/receiver.py', 'systemd/', 'pr-watch/start.sh',
                          'python3 services/pr_watch/watch.py', 'check.py', 'services/none.py', 'shared/none.py'])
        self.assertEqual(old_forms('KIT/playbooks/filter.md, `playbooks/*.md`, python3 paca-analyst/build.py skill, '
                                   '[a](../paca-policies/README.md#b), bin/clones.sh, agents/<name>.md.tmpl'),
                         ['playbooks/filter.md', 'playbooks/*.md', 'paca-analyst/build.py', 'paca-policies/README.md',
                          'bin/clones.sh', 'agents/<name>.md.tmpl'])
        self.assertEqual(old_forms('services/pr_watch/watch.py, setup/check.py, start_tool.py, pr-watch/start.sh stop, '
                                   'state/devloop-paca-receiver/log.md, ~/.config/systemd/user/, devloop-pr-watch, '
                                   'python3 agents/analyst/build.py skill, bin/automerge_gate.py, '
                                   'shared/connections.py'), [])
        self.assertEqual(old_forms('KIT/agents/playbooks/filter.md, agents/profiles/*.md.tmpl, setup/paca_policies/, '
                                   'state/paca-policies/, docs/paca-analyst.md, the skill `paca-analyst`'), [])
        self.assertEqual(old_forms('python3 -m unittest discover -s tests, tests/test_kit.py, ../tests/test_check.py'),
                         ['discover -s tests', 'tests/test_kit.py', '../tests/test_check.py'])
        self.assertEqual(old_forms('python3 -m unittest discover -s tests -t ., tests/commands/test_kit.py, '
                                   'tests/test_starts.py, test_check.py'), [])
        self.assertEqual(old_forms('tests.test_paca_api, tests.setup.test_none.NoneTest.test_x, tests.test_starts, '
                                   'tests.shared.paca.test_paca_api'), ['tests.test_paca_api', 'tests.setup.test_none'])
        self.assertEqual(old_forms('python3 story.py, <br/>story.py'), ['python3 story.py', '<br/>story.py'])
        self.assertEqual(commands_named('# devloop filter\n`KIT/bin/devloop story open`, `devloop  story-check`'),
                         ['story', 'story-check'])
        self.assertEqual(commands_named("'run devloop '\n    f'stroy open'\n# devloop stroy"), ['stroy', 'stroy'])


if __name__ == '__main__':
    unittest.main()
