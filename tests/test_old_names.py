"""No file of the kit gives an agent, its profile or one of the two programs the name that it had in an older kit. And
none has the full name of an agent, such as devloop-developer: agent_name() makes it, of `team.name` and the role. Only
README.md and docs/ have full names, as people see them, and workplace.toml has the profiles.

It cannot see a name that code puts together in another way, and a file that git does not track yet."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from shared.kit_folder import KIT_FOLDER as ROOT
from shared.team.roles import OLD_NAMES, OLD_PROFILES, TeamRole, agent_name

# conductor, developer, reviewer and filter are words too, and roles of this kit as well. A name with _ is no word and
# counts anywhere.
OLD_NAME = re.compile('|'.join((
    r'(?<![\w-])(?:devloop-(?:watch|receiver)|state/watch|pr-watch|paca-receiver)(?![\w-])',
    rf"(?<![\w-])(?:{'|'.join(OLD_PROFILES)})(?:-[0-9a-f]{{4}})?(?![\w-])",
    rf"(?<![\w-])(?:{'|'.join(name for name in OLD_NAMES if '_' in name)})(?![\w-])")), re.A)
# Also where code or a text leaves the role open, as in f'devloop-{role}' and devloop-<role>.
FULL_NAME = re.compile(rf"(?<![\w-])devloop-(?:(?:{'|'.join(TeamRole)})(?![\w-])|[{{<])", re.A)
# {file: (what these words are there, each word as it is found)}
STEPS = ('the steps of an update name the programs, the unit and the folders of the older kit',
         ['pr-watch', 'paca-receiver', *['devloop-watch'] * 5, 'state/watch', 'paca-receiver'])
ON_PURPOSE = {
    'README.md': STEPS,
    'docs/guide-ko.md': STEPS,
    'docs/compared-with-super-agent.md': ('a folder of the other project', ['pr-watch']),
    'shared/old_pr_watch.py': ('it looks for the old program and says how to stop it',
                               ['devloop-watch', 'pr-watch', 'devloop-watch']),
    'commands/agent_tools.py': ('a folder of the clones', ['reviewer_hard'])}


def names_in(folder, pattern):
    """{file: the names in its path and in it} for the files that git tracks. tests/ is left out: it has the older kits,
    and what people read."""
    listed = subprocess.run(['git', 'ls-files', '-z'], cwd=folder, capture_output=True, text=True,
                            check=True).stdout.split('\0')
    found = {name: [match[0] for text in (name, (folder / name).read_text(encoding='utf-8'))
                    for match in pattern.finditer(text)]
             for name in listed if (folder / name).is_file() and not name.startswith('tests/')}
    return {name: names for name, names in found.items() if names}


class OldNamesTest(unittest.TestCase):
    def test_an_old_name_stands_only_where_it_is_another_word(self):
        self.assertEqual(names_in(ROOT, OLD_NAME), {name: words for name, (_, words) in ON_PURPOSE.items()})

    def test_a_full_name_stands_only_in_the_documents_and_as_a_profile(self):
        found = {name: names for name, names in names_in(ROOT, FULL_NAME).items()
                 if name != 'README.md' and not name.startswith('docs/')}
        self.assertEqual(found, {'workplace.toml': [f'devloop-{role}' for role in TeamRole]})
        self.assertEqual((ROOT / 'workplace.toml').read_text(encoding='utf-8').count('\nprofile = "devloop-'), 7)

    def test_one_function_puts_the_teams_name_and_a_role_together(self):
        """Each use of the team's name is given to it, and it gets no other name."""
        code = ''.join(path.read_text(encoding='utf-8') for folder in ('commands', 'services', 'setup', 'shared')
                       for path in (ROOT / folder).rglob('*.py') if path != ROOT / 'shared' / 'team' / 'roles.py')
        calls = len(re.findall(r"agent_name\([\w.]+\['team'\]\['name'\], ", code))
        self.assertGreater(calls, 0)
        self.assertEqual((code.count('agent_name('), code.count("['team']['name']")), (calls, calls))
        self.assertEqual((agent_name('acme', TeamRole.FILTER_HARD), agent_name('acme', 'analyst')),
                         ('acme-filter-hard', 'acme-analyst'))

    def test_a_name_is_found_in_each_kind_of_file(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        subprocess.run(['git', 'init', '-q'], cwd=folder, check=True)
        files = {'commands/team.py': ("cfg['team']['filter_hard'], f'devloop-{role}'", ['filter_hard'], ['devloop-{']),
                 'agents/profiles/devloop_developer.md.tmpl': ('the role `devloop-developer`', ['devloop_developer'],
                                                               ['devloop-developer']),
                 'agents/playbooks/all.md': ('to=devloop-filter-hard, devloop-<role>, role `reviewer`', [],
                                             ['devloop-filter-hard', 'devloop-<']),
                 'docs/안내.md': ('어려운 작업은 developer_hard가 합니다\ndevloop_filter_hard-82de는',
                                ['developer_hard', 'devloop_filter_hard-82de'], []),
                 'services/pr_watch/devloop-watch.service': (
                     'pr-watch, from devloop-receiver; state/watch/log.md, `paca-receiver`가',
                     ['devloop-watch', 'pr-watch', 'devloop-receiver', 'state/watch', 'paca-receiver'], [])}
        for name, (text, *_) in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding='utf-8')
        subprocess.run(['git', 'add', '.'], cwd=folder, check=True)
        for pattern, place in ((OLD_NAME, 1), (FULL_NAME, 2)):
            self.assertEqual(names_in(folder, pattern),
                             {name: file[place] for name, file in files.items() if file[place]})

    def test_what_is_no_name(self):
        for text in ('The conductor asks the reviewer, and "the filter" answers.', '`developer-hard`', 'to=filter',
                     '[team.reviewer-hard]', '~/work/devloop/developer', 'devloop-pr-watch', 'devloop-watch-2',
                     'state/devloop-paca-receiver/log.md', 'services/pr_watch/watch.py', 'DEVLOOP WATCH',
                     'the devloop-developers', 'my-devloop-filter'):
            self.assertNotRegex(text, f'{OLD_NAME.pattern}|{FULL_NAME.pattern}')


if __name__ == '__main__':
    unittest.main()
