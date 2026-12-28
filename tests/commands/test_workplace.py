"""`devloop workplace convert`: the JSON file of an older kit becomes TOML. Each value here is made up."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from commands.workplace import by_path, convert, toml_text
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.settings import toml_name

OLD, NEW, BACKUP = 'workplace.local.json', 'workplace.local.toml', 'workplace.local.json.old'
MADE_UP = {
    '_note': 'Grüße 😀\n"quoted" \\ back\tslash', '_about': 'v0',
    '_my "note" für a.b': {'c d': 'v1', 'e.f': {'g': 'v2'}}, '_my "note" für a': 'v3',
    'paca': {'enabled': False, 'task_prefix': 'KLMN', 'members': {'filter': '4a4a4a4a'},
             'url': 'https://paca.example.org/#x'},
    'agent_tools': {'semble': {'roles': ['developer_hard', 'filter_hard']}, 'agentsview': {}},
    'watch': {'notify_command': "tee '~/x'  # y", 'interval_seconds': 4711},
    'merge_policy': {'approvers': []},
    'repo': 'acme/app', 'owner_login': '', 'paused': True,
}


class ConvertTest(unittest.TestCase):
    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.kit)
        for name in ('workplace.toml', 'workplace.local.example.toml'):
            shutil.copy(ROOT / name, self.kit)
        (self.kit / 'state' / 'stories').mkdir(parents=True)
        self.old(MADE_UP)
        (self.kit / OLD).chmod(0o640)

    def old(self, settings):
        self.settings = settings
        (self.kit / OLD).write_text(json.dumps(settings))

    def files(self):
        return {path.name: (path.lstat().st_mode & 0o777, path.lstat().st_mtime_ns,
                            os.readlink(path) if path.is_symlink() else path.read_bytes())
                for path in self.kit.iterdir() if path.is_symlink() or path.is_file()}

    def run_it(self, command, code):
        done = subprocess.run([sys.executable, ROOT / 'bin' / 'devloop', 'workplace', command], text=True,
                              capture_output=True, env=dict(os.environ, DEVLOOP_KIT=str(self.kit)))
        said = done.stdout + done.stderr
        self.assertEqual(done.returncode, code, said)
        return said

    def convert(self, code=0):
        """What the command says. It holds none of the values; true and false are words of its own."""
        said = self.run_it('convert', code)
        for value in by_path(self.settings).values():
            for word in value if isinstance(value, list) else [value]:
                if word not in ('', None, True, False, {}):
                    self.assertNotIn(str(word), said)
        return said

    def refused(self, *words):
        """It refuses with these words, and every file is as it was."""
        before, said = self.files(), self.convert(1)
        self.assertEqual((said[:8], self.files()), ('REFUSED ', before))
        for word in words:
            self.assertIn(word, said)

    def test_every_value_is_kept_and_a_second_run_changes_nothing(self):
        before, said = self.files(), self.convert()
        after = self.files()
        self.assertEqual(json.dumps(tomllib.loads(after[NEW][2].decode()), sort_keys=True),
                         json.dumps(MADE_UP, sort_keys=True))
        self.assertEqual((after.pop(NEW)[0], after.pop(BACKUP)), (0o600, before.pop(OLD)))
        self.assertEqual(after, before)
        self.assertEqual(said.splitlines()[0].removeprefix('CONVERTED ').split(', '),
                         [toml_name(path) for path in by_path(MADE_UP)])
        self.assertIn('task_prefix = "KLMN"  # one to ten capital letters and digits\n', (self.kit / NEW).read_text())
        after = self.files()
        self.assertEqual(self.convert()[:8], 'ALREADY ')
        self.assertEqual(self.files(), after)

    def test_what_it_refuses(self):
        record = self.kit / 'state' / 'stories' / 'K-1.json'
        for text in ('{"state": "tasks"}', '{"state": '):       # an open Story, and a record that cannot be read
            record.write_text(text)
            self.refused('K-1 is not closed')
        record.write_text('{"state": "merged"}')
        for take in (Path.touch, lambda path: path.symlink_to('nothing')):
            take(self.kit / BACKUP)
            self.refused(BACKUP)
            (self.kit / BACKUP).unlink()
        self.old({'paca': {'url': None, 'web_url': 'x://y'}, 'team': {'filter': {'effort': None}},
                  'limits': [{'z9': 8}]})
        self.refused(': paca.url, team.filter.effort, limits\n', 'take the key out', '"effort": ""')
        self.old({'repo': 'acme\x7fapp'})
        self.refused('unusual characters')
        self.old({'repo': 'acme/app'})
        (self.kit / OLD).write_text('{"repo": "acme/app"')
        self.refused('line 1, column 20')
        (self.kit / OLD).unlink()
        self.refused('workplace.local.example.toml')

    def test_a_file_with_the_name_of_a_temporary_one_stays_as_it_is(self):
        there, before = self.kit / f'{NEW}.tmp', self.files()[OLD]
        for take in (lambda: there.write_text('x'), lambda: there.symlink_to(OLD)):
            take()
            occupied = self.files()[there.name]
            self.convert()
            after = self.files()
            self.assertEqual((after[NEW][0], after[BACKUP], after[there.name]), (0o600, before, occupied))
            self.assertEqual(tomllib.loads(after[NEW][2].decode()), MADE_UP)
            for path in (there, self.kit / NEW):
                path.unlink()
            (self.kit / BACKUP).rename(self.kit / OLD)
        before = self.files()
        with mock.patch('os.replace', side_effect=OSError), self.assertRaises(OSError):
            convert(self.kit)
        self.assertEqual(self.files(), before)      # its own temporary file is gone

    def test_a_kit_without_the_toml_files_is_told_to_get_them(self):
        (self.kit / 'workplace.json').write_text('{}')
        (self.kit / 'workplace.toml').unlink()
        for command in ('convert', 'show'):
            self.assertRegex(self.run_it(command, 1), '^configuration_error: .*\n.* workplace.toml and .* convert`\n$')

    def test_a_value_of_ones_own_in_the_old_shared_file_is_not_lost(self):
        # The last workplace.json had these settings, but for two that came later and one that is gone.
        shared = tomllib.loads((ROOT / 'workplace.toml').read_text())
        del shared['limits']['hard_lane_after_fixes'], shared['paca_receiver']['read_error_limit']
        shared['paca']['version'] = 'v0.24.0'
        self.assertEqual(len(by_path(shared)), 141, 'a new setting: it was not in that file, so NOT_COMPARED needs it')
        shared['_about'] = 'v0'
        shipped = json.dumps(shared)
        shared.update(repo='other/repo', mine={'a': 'b9'})      # the file of this machine has another repo
        shared['limits']['max_changed_lines'] = 777
        shared['doc_tasks']['board_links'], shared['paca_receiver']['port'] = 0, 9890.0     # false and 9890 in TOML
        shared['team']['conductor']['effort'] = None        # TOML has none
        del shared['team']['developer']['effort']
        (self.kit / 'workplace.json').write_text(json.dumps(shared))
        self.refused(': paca_receiver.port, doc_tasks.board_links, limits.max_changed_lines, team.conductor.effort, '
                     'mine.a, team.developer.effort\n', 'delete workplace.json', '"effort": ""')
        (self.kit / 'workplace.json').write_text(shipped)       # as it was shipped it is no obstacle: it has an _about,
        self.convert()                                          # and so has this file of the machine
        for name in (NEW, BACKUP):
            (self.kit / name).unlink()
        self.old({'repo': 'acme/app'})                          # and this one has none
        self.convert()

    def test_the_check_names_an_old_file_that_is_left_over(self):
        self.convert()
        self.assertNotIn('left over', self.run_it('check', 1))      # the made-up values are no good settings
        for name in ('workplace.json', OLD):
            (self.kit / name).write_text('{"other": 1}')        # not read, or the check would name it as an error
        self.assertEqual([line.split(' is left over')[0] for line in self.run_it('check', 1).splitlines()
                          if 'left over' in line], ['WARN workplace.json', f'WARN {OLD}'])

    def test_the_order_and_the_comments_are_those_of_the_example(self):
        example = '# The head.\n\nb = 1  # beside b\na = ""\n\n# Above the table.\n[t]\n# above c\nc = ""  # beside c\n'
        settings = {'t': {'d': True, 'c': 'x' * 110}, 'new': {'e': []}, 'a': 'y', 'z': 2, 'b': 3}
        self.assertEqual(toml_text(settings, example),
                         'b = 3  # beside b\na = "y"\nz = 2\n\n# Above the table.\n[t]\n# above c\n# beside c\n'
                         f'c = "{"x" * 110}"\nd = true\n\n[new]\ne = []\n')


if __name__ == '__main__':
    unittest.main()
