"""The README's table of the team names the models that workplace.toml gives the agents."""
import re
import tomllib
import unittest

from shared.kit_folder import KIT_FOLDER as ROOT
from shared.team.roles import ROLE_ORDER

# | `devloop-role` | CLI | label (`model`), effort ... |, where only some rows have the model's id
TEAM_ROW = re.compile(r'^\| `devloop-(?P<role>[\w-]+)` \| [^|]+ \| (?P<label>[^|(,]+?)(?: \(`(?P<model>[^`]+)`\))?,', re.M)


def rows_of_the_team():
    readme = (ROOT / 'README.md').read_text(encoding='utf-8')
    section = readme.split('\n## The team\n')[1].split('\n## ')[0]
    return [row.groupdict() for row in TEAM_ROW.finditer(section)]


class TeamModelsTest(unittest.TestCase):
    def test_the_readme_names_the_models_of_workplace_toml(self):
        team = tomllib.loads((ROOT / 'workplace.toml').read_text(encoding='utf-8'))['team']
        rows = rows_of_the_team()
        self.assertEqual([row['role'] for row in rows], list(ROLE_ORDER))
        for row in rows:
            agent = team[row['role']]
            with self.subTest(row['role']):
                self.assertEqual(row['label'], agent['label'])
                self.assertIn(row['model'], (None, agent['model']))


if __name__ == '__main__':
    unittest.main()
