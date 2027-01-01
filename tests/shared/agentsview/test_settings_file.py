"""Which settings of AgentsView would lead a look to another machine, or let another machine in."""
import shutil
import tempfile
import unittest
from pathlib import Path

from shared.agentsview.settings_file import why_look_would_leave_machine


class SettingsFileTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        self.file = self.home / '.agentsview' / 'config.toml'

    def reason_for(self, settings, name='config.toml'):
        file = self.file.with_name(name)
        file.parent.mkdir(exist_ok=True)
        file.write_bytes(settings)
        reason = why_look_would_leave_machine(self.home)
        self.assertEqual(file.read_bytes(), settings)
        return reason

    def test_without_the_file_nothing_leads_elsewhere(self):
        self.assertIsNone(why_look_would_leave_machine(self.home))

    def test_settings_that_stay_on_this_machine(self):
        for settings in (b'', b'port = 9000\nremote_hosts = []', b'host = ""', b'host = "127.0.0.1"',
                         b'host = "localhost"', b'host = "::1"', b'[proxy]\nmode = "caddy"',
                         b'[proxy]\nbind_host = "127.0.0.1"',
                         b'[remote]\nurl = "https://example.com"'):     # which --local passes over
            with self.subTest(settings):
                self.assertIsNone(self.reason_for(settings))

    def test_settings_that_do_not(self):
        for settings, reason in (
                (b'[[remote_hosts]]\nhost = "other"', 'name remote hosts'),
                *((b'host = "%b"' % host, 'other machines can reach') for host in (
                    b'0.0.0.0', b'::', b'203.0.113.7', b'example.com')),
                (b'host = "127.0.0.1"\n[proxy]\nbind_host = "0.0.0.0"', 'other machines can reach'),
                (b'host = "127.0.0.1"\nHost = "0.0.0.0"', 'other machines can reach'),
                (b'host = ', 'could not be read'), (b'host = "\xff"', 'could not be read'),
                (b'proxy = "caddy"', 'could not be read'), (b'[[proxy]]', 'could not be read')):
            with self.subTest(settings):
                self.assertIn(reason, self.reason_for(settings))

    def test_without_a_config_toml_the_older_config_json_counts(self):
        self.assertIsNone(self.reason_for(b'{"port": 9000}', 'config.json'))
        for settings, reason in (
                (b'{"host": "0.0.0.0"}', 'other machines can reach'), (b'{"host": ', 'could not be read'),
                (b'[]', 'could not be read'),
                (b'{"remote_hosts": [{"host": "other", "transport": "ssh"}]}', 'name remote hosts')):
            with self.subTest(settings):
                self.assertIn(reason, self.reason_for(settings, 'config.json'))
        self.assertIsNone(self.reason_for(b'port = 9000'))      # the config.toml, beside the last config.json

    def test_a_file_that_cannot_be_opened(self):
        self.file.mkdir(parents=True)
        self.assertIn('could not be read', why_look_would_leave_machine(self.home))
