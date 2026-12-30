"""How devloop-pr-watch starts: with the settings of its own table checked, and only these; and not beside an old
one. And how it goes on: with the settings as they are before each look."""
import fcntl
import os
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from setup.update.toml_text import toml_text
from services.pr_watch.watch import main
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.reread_settings import SettingsReader


class Stop(BaseException):
    """Ends the loop of `run`."""


class StartTest(unittest.TestCase):
    def setUp(self):
        self.settings = tomllib.loads((ROOT / 'workplace.toml').read_text())

    def looks(self, command='once', old=False):
        """How often devloop-pr-watch looked. The look itself is a stand-in, and so is the `old` program.
        The program holds its lock file open until it ends, so the test closes it."""
        with tempfile.TemporaryDirectory() as kit, mock.patch.dict('os.environ', DEVLOOP_KIT=kit), \
                mock.patch('sys.argv', ['pr_watch', *command.split()]), mock.patch('builtins.print'), \
                mock.patch('services.pr_watch.watch.open', lambda *args: self.enterContext(open(*args)), create=True), \
                mock.patch('services.pr_watch.watch.look_once', return_value=([], [])) as look_once:
            self.look_once = look_once
            (Path(kit) / 'workplace.toml').write_text(toml_text(self.settings))
            if old:
                (Path(kit) / 'state' / 'watch').mkdir(parents=True)
                fcntl.flock(self.enterContext(open(f'{kit}/state/watch/watch.lock', 'w')), fcntl.LOCK_EX)
            main()
        return look_once.call_count

    def looks_of_run(self, *saved, command='run'):
        """`run` with one look more than texts are `saved`: each becomes workplace.local.toml while it sleeps. Returns
        the intervals that the looks had, the sleeps, and how often the user was alerted."""
        texts, sleeps = list(saved), []

        def sleep(seconds):
            sleeps.append(seconds)
            if not texts:
                raise Stop
            (Path(os.environ['DEVLOOP_KIT']) / 'workplace.local.toml').write_text(texts.pop(0))
        with mock.patch('time.sleep', sleep), self.assertRaises(Stop), \
                mock.patch('shared.reread_settings.notify_user', return_value=True) as notify:
            self.looks(command)
        intervals = [call.args[0]['watch']['interval_seconds'] for call in self.look_once.mock_calls]
        return intervals, sleeps, notify.call_count

    def test_a_saved_interval_holds_from_the_next_look_and_a_wrong_file_ends_nothing(self):
        saved = ['[watch]\ninterval_seconds = 47\n', '[watch]\ninterval_seconds = ', '[watch]\ninterval_seconds = 0\n',
                 '[watch]\ninterval_seconds = 48\n']
        intervals = [300, 47, 47, 47, 48]
        self.assertEqual(self.looks_of_run(*saved), (intervals, intervals, 1))
        self.assertEqual(self.looks_of_run(*saved, command='run --dry-run'), ([300] * 5, [300] * 5, 0))

    def test_a_reading_of_the_settings_that_fails_does_not_keep_it_from_looking(self):
        with mock.patch.object(SettingsReader, 'settings_for_this_round', side_effect=RuntimeError):
            self.assertEqual(self.looks_of_run(''), ([300, 300], [300, 300], 0))

    def test_a_missing_setting_of_its_own_stops_it_and_is_named(self):
        for name in ('interval_seconds', 'idle_no_report_seconds', 'processing_stall_seconds', 'renotify_seconds',
                     'poll_error_limit'):
            value = self.settings['watch'].pop(name)
            with self.assertRaisesRegex(SystemExit, rf'^configuration_error:\n- watch\.{name} is missing: .*\)$'):
                self.looks()
            self.settings['watch'][name] = value

    def test_the_test_alert_is_sent_only_with_right_settings_of_its_own(self):
        right = self.settings['watch']
        with mock.patch('services.pr_watch.watch.notify_user') as notify:
            for name, value in (('notify_webhook_env', ['x']), ('notify_webhok_env', 'X')):
                self.settings['watch'] = {**right, name: value}
                with self.assertRaisesRegex(SystemExit, rf'^configuration_error:\n- watch\.{name} .*\)$'):
                    self.looks('test-notify')
            notify.assert_not_called()
            self.settings['watch'] = right
            self.looks('test-notify')
            notify.assert_called_once()

    def test_a_wrong_setting_of_another_table_does_not_stop_it(self):
        self.settings['limits']['max_changed_lines'] = self.settings['mode'] = 'x'
        del self.settings['paca_receiver']['read_error_limit']
        self.assertEqual(self.looks(), 1)

    def test_beside_a_program_with_the_old_name_it_does_not_start(self):
        with self.assertRaisesRegex(SystemExit, '^OLD_PROGRAM devloop-watch, .* Stop it with '):
            self.looks(old=True)


if __name__ == '__main__':
    unittest.main()
