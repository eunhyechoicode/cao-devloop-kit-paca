"""The settings that a program reads again at each round: a good change, wrong files, and what waits for a Story or a
restart."""
import json
import os
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from setup.update.toml_text import toml_text
from shared.alerts import notify_user
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.reread_settings import EFFECTS, SettingsReader
from shared.settings import SETTINGS, board_on, deep_merge, dotted, load
from shared.settings_check import check_settings
from shared.store import Store
from shared.story.status import StoryState

ID = [f'6d1f0c1e-0000-4000-8000-00000000000{n}' for n in range(5)]
OWN = {'owner_login': 'zq-owner', 'limits': {'pr_fix_rounds': 7},
       'paca': {'members': {'devloop-filter': ID[1]}, 'accounts': {'devloop-filter': ID[2]}}}


def check(cfg):
    return check_settings(cfg, board_on(cfg))[0]


class SettingsReaderTest(unittest.TestCase):
    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.kit)
        self.local = self.kit / 'workplace.local.toml'
        shutil.copy(ROOT / 'workplace.toml', self.kit)
        self.save({})
        self.first = load(str(self.kit))
        self.store = Store(self.first, 'devloop-pr-watch')
        self.reader = SettingsReader(self.first, self.store, check)
        patch = mock.patch('shared.reread_settings.notify_user', return_value=True)
        self.notify = patch.start()
        self.addCleanup(patch.stop)

    def save(self, changes):
        """A person saves workplace.local.toml: OWN with these changes."""
        self.local.write_text(toml_text(deep_merge(OWN, changes)))

    def story(self, key, state=StoryState.TASKS):
        folder = self.kit / 'state' / 'stories'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f'{key}.json').write_text(json.dumps({'story': key, 'state': state}))

    def round(self, *names):
        """One round: the values that its settings have for these names, and the new lines of the log."""
        self.settings = self.reader.settings_for_this_round()
        log = Path(self.store.path('log.md'))
        lines = [line.partition(' UTC ')[2] for line in log.read_text().splitlines()] if log.exists() else []
        log.write_text('')
        return [dotted(self.settings, name) for name in names], lines

    def test_a_good_change_counts_at_the_next_round_and_the_log_names_it_without_its_value(self):
        self.assertEqual(self.round('owner_login'), (['zq-owner'], []))
        before = self.settings
        self.save({'owner_login': 'zq-new', 'watch': {'interval_seconds': 47}})
        self.assertEqual(self.round('owner_login', 'watch.interval_seconds'),
                         (['zq-new', 47], ['settings changed: owner_login, watch.interval_seconds']))
        self.assertEqual((before, self.settings), (self.first, load(str(self.kit))))
        self.assertEqual(self.round('owner_login'), (['zq-new'], []))
        self.notify.assert_not_called()

    def test_wrong_files_leave_the_last_good_settings_and_give_one_line_and_one_alert(self):
        good = toml_text(deep_merge(OWN, {'owner_login': 'zq-new'}))

        def unreadable():
            self.local.unlink()
            self.local.mkdir()
        wrong = {
            'no TOML': (lambda: self.local.write_text(good + 'x = zq7\n'), 'workplace.local.toml cannot be read: Inv'),
            'half written': (lambda: self.local.write_text(good[:good.index(ID[1]) + 9]), 'workplace.local.toml can'),
            'not UTF-8': (lambda: self.local.write_bytes(good.encode() + b'#\xff'), 'workplace.local.toml cannot be r'),
            'unreadable': (unreadable, 'workplace.local.toml cannot be read: '),
            'no workplace.toml': ((lambda: (self.kit / 'workplace.toml').unlink()), 'workplace.toml cannot be read: '),
            'an old name': (lambda: self.local.write_text(good + '[clones]\nfilter = "/zq7"\n'), 'configuration_error: '
                            '- clones.filter is from an older kit: use clones.devloop-filter;'),
            'only the old file': (lambda: self.local.rename(self.local.with_suffix('.json')), 'configuration_error: '),
            'the check': (lambda: self.local.write_text(good + '[watch]\ninterval_seconds = "zq7"\n'),
                          'watch.interval_seconds must be a whole number from 1 (workplace.local.toml)'),
        }
        for name, (make_wrong, words) in wrong.items():
            with self.subTest(name):
                self.setUp()
                make_wrong()
                _, (line,) = self.round()
                self.assertEqual(self.settings, self.first)
                self.assertIn(f'the settings are wrong, the last good ones stay: {words}', line)
                self.assertNotIn('zq7', line + str(self.notify.call_args))
                self.assertEqual((self.round()[1], self.notify.call_count), ([], 1))
                if name == 'no TOML':       # a command ends as before
                    self.assertRaises(tomllib.TOMLDecodeError, load, str(self.kit))

    def test_a_repaired_file_counts_and_the_next_wrong_one_gives_a_new_alert(self):
        self.notify.return_value = False        # no channel took it: it is tried again
        self.local.write_text('x')
        self.round()
        self.save({'mode': 'x'})
        self.assertEqual(self.round()[1], ['the settings are wrong, the last good ones stay: mode must be "act" or '
                                           '"observe", not \'x\' (workplace.local.toml)'])
        self.notify.return_value = True
        self.assertEqual([self.round()[1], self.round()[1], self.notify.call_count], [[], [], 3])
        self.save({'owner_login': 'zq-new'})
        self.assertEqual(self.round('owner_login'),
                         (['zq-new'], ['the settings are good again', 'settings changed: owner_login']))
        self.local.write_text('x')
        self.assertEqual((self.round('owner_login')[0], self.notify.call_count), (['zq-new'], 4))

    def test_with_a_wrong_file_on_disk_the_check_and_the_alert_read_no_file(self):
        self.save({'watch': {'notify_command': f'cat >> {self.kit}/alert'}, 'mode': 'x'})
        wrong = load(str(self.kit))
        self.save({'watch': {'notify_command': f'cat >> {self.kit}/alert'}})
        self.round()
        self.local.write_text('x')
        self.notify.side_effect = notify_user
        _, lines = self.round()
        self.assertIn('USER_ALERT [devloop] the settings are wrong -> github_failed:configuration_error: github_app',
                      lines[1])
        self.assertIn('state/devloop-pr-watch/log.md says what is wrong', (self.kit / 'alert').read_text())
        self.assertEqual(check(self.settings), [])
        self.assertIn('(workplace.local.toml)', *check(wrong))

    def test_a_setting_that_needs_a_restart_keeps_its_value_and_the_log_says_so_once(self):
        self.assertEqual([name for name in EFFECTS if dotted(SETTINGS, name) is None], [])
        changes = {'paca_receiver': {'port': 4711}, 'team': {'devloop-filter': {'effort': 'max', 'label': 'zq'}}}
        self.save(changes)
        settings, lines = self.round('paca_receiver.port', 'team.devloop-filter.effort', 'team.devloop-filter.label')
        self.assertEqual(settings, [9890, 'low', 'zq'])
        self.assertEqual(lines, [
            'settings changed: team.devloop-filter.label',
            'paca_receiver.port: the change takes effect after a restart of devloop-paca-receiver',
            'team.devloop-filter.effort: the change takes effect after a restart of the team (first bin/devloop team '
            'install), devloop-paca-receiver and devloop-pr-watch'])
        self.save({**changes, 'paused': True})
        self.assertEqual(self.round('paused', 'paca_receiver.port'), ([True, 9890], ['settings changed: paused']))
        self.save({'team': changes['team'], 'paused': True})
        self.assertEqual(self.round()[1], ['settings changed back, nothing waits for them: paca_receiver.port'])

    def test_a_change_during_a_story_waits_or_counts_at_once_with_the_storys_key_in_the_log(self):
        self.save({'base_branch': 'zq-1'})
        self.assertEqual(self.round('base_branch'), (['zq-1'], ['settings changed: base_branch']))      # none is open
        self.story('DEV-1')
        self.save({'base_branch': 'zq-2', 'limits': {'pr_fix_rounds': 9}, 'merge_policy': {'approvers': ['zq']}})
        names = 'base_branch', 'limits.pr_fix_rounds', 'merge_policy.approvers'
        self.assertEqual(self.round(*names), (['zq-1', 9, ['zq']], [
            'settings changed: merge_policy.approvers, limits.pr_fix_rounds',
            'settings changed while DEV-1 is open: merge_policy.approvers, limits.pr_fix_rounds',
            'base_branch: the change waits until DEV-1 is closed']))
        self.assertEqual(self.round(*names), (['zq-1', 9, ['zq']], []))
        self.story('DEV-1', StoryState.MERGED)
        self.assertEqual(self.round('base_branch'), (['zq-2'], ['settings changed: base_branch']))

    def test_a_change_waits_only_for_the_stories_that_were_open_when_it_was_seen(self):
        self.story('DEV-1')
        self.save({'base_branch': 'zq-1'})
        self.round()
        self.local.write_text('x')      # wrong while the one Story ends and the next one begins
        self.story('DEV-1', StoryState.ABANDONED)
        self.story('DEV-2')
        self.assertEqual(self.round('base_branch')[0], ['main'])
        self.save({'base_branch': 'zq-1', 'repo': 'zq/new'})
        self.assertEqual(self.round('base_branch', 'repo'), (['zq-1', 'your-org/your-repo'], [
            'the settings are good again', 'settings changed: base_branch',
            'repo: the change waits until DEV-2 is closed']))

    def test_settings_that_the_check_compares_wait_together(self):
        def ids(member, account):
            return {'paca': {'members': {'devloop-filter': member}, 'accounts': {'devloop-filter': account}}}
        names = 'paca.members.devloop-filter', 'paca.accounts.devloop-filter'
        self.story('DEV-1')
        self.save(ids(ID[2], ID[2]))
        self.round()
        self.story('DEV-1', StoryState.MERGED)
        self.story('DEV-2')
        self.save(ids(ID[2], ID[3]))
        self.assertEqual(self.round(*names), (ID[1:3], [f"{', '.join(names)}: the change waits until DEV-2 is closed"]))
        self.save({**ids(ID[2], ID[3]), 'paca': {'enabled': False, 'key_file': 'zq'}})     # wrong with the board on
        names = 'paca.enabled', 'paca.key_file'
        self.assertEqual(self.round(*names)[0], [True, ''])
        self.story('DEV-2', StoryState.MERGED)
        self.assertEqual(self.round(*names)[0], [False, 'zq'])
        self.notify.assert_not_called()

    def test_without_workplace_local_toml_the_shipped_values_hold(self):
        self.local.unlink()
        self.assertEqual(self.round('owner_login', 'limits.pr_fix_rounds'), (['your-login', 3], [
            'settings changed: owner_login, paca.members.devloop-filter, paca.accounts.devloop-filter, '
            'limits.pr_fix_rounds']))
