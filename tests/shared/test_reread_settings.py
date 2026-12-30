"""The settings that a program reads again at each round: a good change, wrong files, and what waits for a Story or a
restart."""
import json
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
WRONG, SAYS_WHY = 'the settings are wrong, the last good ones stay: ', '; `bin/devloop workplace check` says why'
ALERT = ('[devloop] the settings are wrong', 'workplace.toml or workplace.local.toml is wrong, so devloop-pr-watch '
         'goes on with the last good settings. state/devloop-pr-watch/log.md says what is wrong.')
# When a change takes effect: what the table has to say at least.
NEXT_STORY = ('repo', 'base_branch', 'checks', 'doc_tasks', 'paca.enabled', 'paca.url', 'paca.project_id',
              'paca.task_prefix', 'paca.statuses', 'paca.types', 'paca.members', 'paca.accounts')
RESTART_OF_RECEIVER = (
    'paca_receiver.name', 'paca_receiver.address', 'paca_receiver.listen_on_every_interface', 'paca_receiver.port',
    'paca_receiver.path', 'paca_receiver.cert_file', 'paca_receiver.key_file', 'paca_receiver.secret_file',
    'paca_receiver.start_secret_file')
RESTART_OF_TEAM = [f'team.devloop-{role}.{name}' for role in (
    'conductor', 'developer', 'developer-hard', 'reviewer', 'reviewer-hard', 'filter', 'filter-hard')
    for name in ('profile', 'provider', 'model', 'effort', 'workdir')]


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

    def next_story(self):
        """Between two rounds DEV-1 is closed and DEV-2 opened."""
        self.story('DEV-1', StoryState.MERGED)
        self.story('DEV-2')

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
            'only the old file': (lambda: self.local.rename(self.local.with_suffix('.json')), 'configuration_error: '),
        }
        for name, (make_wrong, words) in wrong.items():
            with self.subTest(name):
                self.setUp()
                make_wrong()
                _, (line,) = self.round()
                self.assertEqual(self.settings, self.first)
                self.assertIn(WRONG + words, line)
                self.assertNotIn('zq7', line)
                self.assertEqual(self.notify.call_args.args[2:], ALERT)
                self.assertEqual((self.round()[1], self.notify.call_count), ([], 1))
                if name == 'no TOML':       # a command ends as before
                    self.assertRaises(tomllib.TOMLDecodeError, load, str(self.kit))

    def test_the_log_and_the_alert_name_a_wrong_setting_without_its_value(self):
        for name, value in (('mode', 'zq7'), ('watch.interval_seconds', 'zq7'),
                            ('merge_policy.approvers', ['zq-owner']), ('agent_tools.semble.roles', ['filter']),
                            ('team.devloop-filter.profile', 'devloop_filter'), ('clones.filter', '/zq7'),
                            ('paca."z q"', 1)):
            with self.subTest(name):
                self.setUp()
                *tables, key = name.replace('"', '').split('.')
                changes = {key: value}
                for table in reversed(tables):
                    changes = {table: changes}
                self.save({**changes, 'paused': True})
                self.assertEqual(self.round('paused'), ([False], [WRONG + name + SAYS_WHY]))
                self.assertEqual(self.notify.call_args.args[2:], ALERT)

    def test_a_repaired_file_counts_and_the_next_wrong_one_gives_a_new_alert(self):
        clock = self.enterContext(mock.patch('time.monotonic', return_value=0))
        self.notify.return_value = False        # no channel took it: it is tried again
        self.local.write_text('x')
        self.round()
        self.save({'mode': 'x'})
        clock.return_value = 300
        self.assertEqual(self.round()[1], [f'{WRONG}mode{SAYS_WHY}'])
        self.notify.return_value, clock.return_value = True, 600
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

    def test_the_table_has_the_time_of_each_setting_and_what_to_restart(self):
        expected = {
            'watch.name': ('after a restart', 'devloop-pr-watch'),
            **dict.fromkeys(NEXT_STORY, ('at the next Story', '')),
            **dict.fromkeys(RESTART_OF_RECEIVER, ('after a restart', 'devloop-paca-receiver')),
            **dict.fromkeys(RESTART_OF_TEAM, ('after a restart', 'the team (first bin/devloop team install), '
                                                                 'devloop-paca-receiver and devloop-pr-watch'))}
        self.assertEqual({name: EFFECTS.get(name) for name in expected}, expected)
        self.assertEqual([name for name in EFFECTS if dotted(SETTINGS, name) is None], [])

    def test_a_setting_that_needs_a_restart_keeps_its_value_and_the_log_says_so_once(self):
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

    def test_two_settings_of_one_table_wait_each_for_its_own_story(self):
        self.story('DEV-1')
        self.save({'checks': {'ci': 'zq-1'}})
        self.assertEqual(self.round()[1], ['checks.ci: the change waits until DEV-1 is closed'])
        self.next_story()
        self.save({'checks': {'ci': 'zq-1', 'policy': 'zq-2'}})
        self.assertEqual(self.round('checks.ci', 'checks.policy'), (['zq-1', 'devloop/merge-policy'], [
            'settings changed: checks.ci', 'checks.policy: the change waits until DEV-2 is closed']))

    def test_settings_that_the_check_compares_wait_together(self):
        def ids(member, account):
            return {'paca': {'members': {'devloop-filter': member}, 'accounts': {'devloop-filter': account}}}
        names = 'paca.members.devloop-filter', 'paca.accounts.devloop-filter'
        self.story('DEV-1')
        self.save(ids(ID[2], ID[2]))
        self.round()
        self.next_story()
        self.save(ids(ID[2], ID[3]))
        self.assertEqual(self.round(*names), (ID[1:3], [f"{', '.join(names)}: the change waits until DEV-2 is closed"]))
        self.notify.assert_not_called()

    def test_only_what_is_wrong_without_the_new_paca_enabled_waits_with_it(self):
        def switched_off(seconds, **paca):
            return {'paca': {'enabled': False, **paca}, 'paca_receiver': {'read_interval_seconds': seconds}}
        names = 'paca.enabled', 'paca_receiver.read_interval_seconds', 'paca.key_file'
        self.story('DEV-1')
        self.save(switched_off(47, key_file='zq'))      # no path: wrong while the board is on
        self.assertEqual(self.round(*names), ([True, 47, ''], [
            'settings changed: paca_receiver.read_interval_seconds',
            'paca.enabled: the change waits until DEV-1 is closed',
            'paca.key_file: the change waits until DEV-1 is closed']))
        self.assertEqual(self.round(*names), ([True, 47, ''], []))
        self.next_story()
        self.save(switched_off(48, key_file='zq'))
        self.assertEqual(self.round(*names)[0], [False, 48, 'zq'])
        self.save({'paca': {'key_file': 'zq'}})     # on again, which waits, and wrong then
        self.assertEqual(self.round(*names)[0], [False, 600, 'zq'])
        self.story('DEV-2', StoryState.MERGED)
        self.assertEqual(self.round(*names), ([False, 600, 'zq'], [f'{WRONG}paca.key_file{SAYS_WHY}']))

    def test_paca_enabled_waits_longer_when_the_check_needs_another_setting_that_waits(self):
        self.save({'paca': {'enabled': False, 'url': 'zq'}})
        self.round()
        self.story('DEV-1')
        self.save({'paca': {'url': 'zq'}})
        self.round()
        self.next_story()
        self.save({'paca': {'url': 'https://zq.example.com'}, 'paca_receiver': {'read_interval_seconds': 47}})
        names = 'paca.enabled', 'paca.url', 'paca_receiver.read_interval_seconds'
        self.assertEqual(self.round(*names), ([False, 'zq', 47], [
            'settings changed: paca_receiver.read_interval_seconds', 'paca.url: the change waits until DEV-2 is closed',
            'paca.enabled: the change waits until DEV-2 is closed']))
        self.assertEqual(self.round(*names), ([False, 'zq', 47], []))
        self.story('DEV-2', StoryState.MERGED)
        self.assertEqual(self.round(*names)[0], [True, 'https://zq.example.com', 47])
        self.notify.assert_not_called()

    def test_a_member_waits_with_the_account_that_the_check_names_until_the_board_is_off(self):
        same = {'members': {'devloop-filter': ID[2]}, 'accounts': {'devloop-filter': ID[2]}}   # wrong with the board on
        self.story('DEV-1')
        self.save({'paca': same})
        self.round()
        self.next_story()
        self.save({'paca': {**same, 'enabled': False}})
        names = 'paca.enabled', 'paca.members.devloop-filter', 'paca.accounts.devloop-filter'
        self.assertEqual(self.round(*names), ([True, *ID[1:3]], [
            f'{name}: the change waits until DEV-2 is closed' for name in names[:2]]))
        self.assertEqual(self.round(*names), ([True, *ID[1:3]], []))
        self.story('DEV-2', StoryState.MERGED)
        self.assertEqual(self.round(*names)[0], [False, ID[2], ID[2]])
        self.notify.assert_not_called()

    def test_without_workplace_local_toml_the_shipped_values_hold(self):
        self.local.unlink()
        self.assertEqual(self.round('owner_login', 'limits.pr_fix_rounds'), (['your-login', 3], [
            'settings changed: owner_login, paca.members.devloop-filter, paca.accounts.devloop-filter, '
            'limits.pr_fix_rounds']))
