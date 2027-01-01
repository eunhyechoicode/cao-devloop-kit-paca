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

    def reason_for(self, settings):
        self.file.parent.mkdir(exist_ok=True)
        self.file.write_bytes(settings)
        reason = why_look_would_leave_machine(self.home)
        self.assertEqual(self.file.read_bytes(), settings)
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
                (b'host = ', 'could not be read'), (b'host = "\xff"', 'could not be read')):
            with self.subTest(settings):
                self.assertIn(reason, self.reason_for(settings))

    def test_a_file_that_cannot_be_opened(self):
        self.file.mkdir(parents=True)
        self.assertIn('could not be read', why_look_would_leave_machine(self.home))
