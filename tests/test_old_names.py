"""No file of the kit gives an agent or one of the two programs the name that it had in an older kit. The seven names of
the agents are those of TeamRole.

It cannot see conductor, developer, reviewer or filter as a name in a diagram, in a sentence without backticks or in the
name of a file or a folder, a name that code puts together, and a file that git does not track yet. Nor can it see a
TOML key with an escape or a quoted part (filter."effort"), a name with blanks inside its backticks, and a word that a
backslash carries into the next line, as the shell allows behind `to=`.
`role: developer` in the head of a profile is a setting of CAO, with CAO's own word."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from shared.kit_folder import KIT_FOLDER as ROOT
from shared.team.roles import OLD_NAMES

OLD = f"(?:{'|'.join(OLD_NAMES)})"
# conductor, developer, reviewer and filter are words too: in a sentence they say what an agent does. So they count only
# where a name stands. A name with _ is no word and counts anywhere.
AS_A_NAME = re.compile('|'.join((
    r'(?<![\w-])(?:devloop-(?:watch|receiver)|state/watch|pr-watch|paca-receiver)(?![\w-])',
    rf"(?<![\w-])(?:devloop_{OLD}(?:-[0-9a-f]{{4}})?|{'|'.join(name for name in OLD_NAMES if '_' in name)})(?![\w-])",
    rf'''(?P<quote>["'`]){OLD}(?P=quote)''',
    rf'(?<![\w-])(?:team|clones|members|accounts|roles)[ \t]*\.[ \t]*{OLD}(?![\w-])',
    # to=filter, and --role filter, also with the name on the next line, where a backslash may end the first.
    rf'(?<!\w)(?:(?<=--)role(?:[ \t]+|[ \t]*\\?\n[ \t]*)|(?:role|roles|to|by|route)=){OLD}(?![\w-])',
    # A key in TOML, also in front of another as in filter.effort, in backticks or behind #; an argument in Python.
    # filter=PASS and filter=3.1 are none: the kit prints a verdict and the minutes of a step so.
    rf'(?:^|(?<=[{{(,`#]))[ \t]*{OLD}(?:[ \t]*\.[ \t]*[\w-]+)*[ \t]*=(?!=|PASS\b|FAIL\b|\d+\.)')), re.M | re.A)
# {file: (what these words are there, each word as it is found)}
STEPS = ('the steps of an update name the programs, the unit and the folders of the older kit',
         ['pr-watch', 'paca-receiver', *['devloop-watch'] * 5, 'state/watch', 'paca-receiver'])
ON_PURPOSE = {
    'README.md': STEPS,
    'docs/guide-ko.md': STEPS,
    'docs/compared-with-super-agent.md': ('a folder of the other project', ['pr-watch']),
    'shared/old_pr_watch.py': ('it looks for the old program and says how to stop it',
                               ['devloop-watch', 'pr-watch', 'devloop-watch', 'devloop-watch']),
    'shared/team/roles.py': ('the jobs', ["'developer'", "'reviewer'", "'filter'"]),
    'shared/story/status.py': ('the status of a task and the stage of a review', ["'filter'", "'filter'"]),
    'shared/story/flow.py': ('the status of a task', ['`filter`']),
    'commands/agent_tools.py': ('the folders of the clones', ['`developer`', '`reviewer_hard`'])}


def old_names_in(folder):
    """{file: the old names in its path and in it} for the files that git tracks. tests/ is left out: the stages, the
    jobs and the older kits there have these words, and a wrong name makes its own test fail."""
    listed = subprocess.run(['git', 'ls-files', '-z'], cwd=folder, capture_output=True, text=True,
                            check=True).stdout.split('\0')
    found = {name: [match[0].strip() for text in (name, (folder / name).read_text(encoding='utf-8'))
                    for match in AS_A_NAME.finditer(text)]
             for name in listed if (folder / name).is_file() and not name.startswith('tests/')}
    return {name: names for name, names in found.items() if names}


class OldNamesTest(unittest.TestCase):
    def test_an_old_name_stands_only_where_it_is_another_word(self):
        self.assertEqual(old_names_in(ROOT), {name: words for name, (_, words) in ON_PURPOSE.items()})

    def test_an_old_name_is_found_in_each_kind_of_file(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        subprocess.run(['git', 'init', '-q'], cwd=folder, check=True)
        files = {'commands/team.py': ("cfg['team']['conductor'], run(filter=1)", ["'conductor'", 'filter=']),
                 'setup/clones.sh': ('get "clones.$1" # clones.reviewer', ['clones.reviewer']),
                 'workplace.toml': ('[team . filter]\nroles = ["reviewer"]\n[clones]\ndeveloper\t= ""\n',
                                    ['team . filter', '"reviewer"', 'developer\t=']),
                 'workplace.local.example.toml': ('[team]\n# filter.effort = ""\n', ['filter.effort =']),
                 'agents/profiles/devloop_developer.md.tmpl': ('the **developer** (role `developer`)',
                                                               ['devloop_developer', '`developer`']),
                 'agents/playbooks/all.md': ('to=reviewer, --role  filter, --role \\\n  conductor',
                                             ['to=reviewer', 'role  filter', 'role \\\n  conductor']),
                 'docs/안내.md': ('`filter = ""`, `--role\nreviewer`, 어려운 작업은 developer_hard가 합니다\n'
                                'devloop_filter_hard-82de는',
                                ['filter =', 'role\nreviewer', 'developer_hard', 'devloop_filter_hard-82de']),
                 'services/pr_watch/devloop-watch.service': ('pr-watch, from devloop-receiver; state/watch/log.md',
                                                             ['devloop-watch', 'pr-watch', 'devloop-receiver',
                                                              'state/watch']),
                 'docs/paca.md': ('`state/paca-receiver/log.md`, `paca-receiver`가',
                                  ['paca-receiver', 'paca-receiver'])}
        for name, (text, _) in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding='utf-8')
        subprocess.run(['git', 'add', '.'], cwd=folder, check=True)
        self.assertEqual(old_names_in(folder), {name: words for name, (_, words) in files.items()})

    def test_what_is_no_name(self):
        for text in ('The conductor asks the reviewer, and "the filter" answers.', '`--stage filter`', 'filter == 1',
                     'the agents in that role\nfilter it', '`filter=PASS`', 'filter=FAIL', 'filter=3.1',
                     '`FIX` filter `PASS`', 'agents/playbooks/conductor.md', '--role\n\nfilter it',
                     'the filter = x', '`devloop-developer-hard`', 'to=devloop-filter', 'team.devloop-reviewer.effort',
                     '~/work/devloop/developer', 'devloop-pr-watch', 'state/devloop-paca-receiver/log.md',
                     'services/pr_watch/watch.py', 'devloop-watch-2', 'DEVLOOP WATCH'):
            self.assertNotRegex(text, AS_A_NAME)


if __name__ == '__main__':
    unittest.main()
