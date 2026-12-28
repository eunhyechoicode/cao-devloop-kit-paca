"""How pr-watch starts: with the settings of its own table checked, and only these."""
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from commands.workplace import toml_text
from services.pr_watch.watch import main
from shared.kit_folder import KIT_FOLDER as ROOT


class StartTest(unittest.TestCase):
    def setUp(self):
        self.settings = tomllib.loads((ROOT / 'workplace.toml').read_text())

    def looks(self):
        """How often pr-watch looked. The look itself is a stand-in."""
        with tempfile.TemporaryDirectory() as kit, mock.patch.dict('os.environ', DEVLOOP_KIT=kit), \
                mock.patch('sys.argv', ['pr_watch', 'once']), mock.patch('builtins.print'), \
                mock.patch('services.pr_watch.watch.tick', return_value=([], [])) as tick:
            (Path(kit) / 'workplace.toml').write_text(toml_text(self.settings))
            main()
        return tick.call_count

    def test_a_missing_setting_of_its_own_stops_it_and_is_named(self):
        for name in ('interval_seconds', 'idle_no_report_seconds', 'processing_stall_seconds', 'renotify_seconds',
                     'poll_error_limit'):
            value = self.settings['watch'].pop(name)
            with self.assertRaisesRegex(SystemExit, rf'^configuration_error:\n- watch\.{name} is missing: .*\)$'):
                self.looks()
            self.settings['watch'][name] = value

    def test_a_wrong_setting_of_another_table_does_not_stop_it(self):
        self.settings['limits']['max_changed_lines'] = self.settings['mode'] = 'x'
        del self.settings['paca_receiver']['read_error_limit']
        self.assertEqual(self.looks(), 1)


if __name__ == '__main__':
    unittest.main()
