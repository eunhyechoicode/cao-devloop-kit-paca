"""The settings in TOML against main's settings before TOML, and how they are read. settings_before_toml.json and
settings_example_before_toml.json are what the kit shipped as JSON, unchanged: no program reads them. They and the two
tests that compare with them go when the settings are done."""
import ast
import json
import re
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

from shared.kit_folder import KIT_FOLDER as ROOT
from shared.settings import dotted, load

# A setting for which the code has a default of its own, the file, and the code's words before the default.
DEFAULTS = (
    ('cao.api', 'shared/cao/api.py', "'cao.api') or "),
    ('cao.api', 'commands/team.py', "'cao.api') or "),
    ('cao.token_env', 'shared/settings.py', "'cao.token_env') or "),
    ('cao.token_env', 'commands/team.py', "'cao.token_env') or "),
    ('cao.token_env', 'commands/workplace.py', "'cao.token_env') or "),
    ('cao.session', 'commands/team.py', "'cao.session') or "),
    ('cao.group', 'commands/team.py', "'cao.group') or "),
    ('merge_policy.default', 'shared/settings.py', "get('default', "),
    ('merge_policy.require_current_head', 'shared/settings.py', "get('require_current_head', "),
    ('doc_tasks.dir', 'commands/story_doc.py', "get('dir') or "),
    ('limits.max_changed_lines', 'commands/merge_gate.py', "get('max_changed_lines') or "),
    ('watch.interval_seconds', 'services/pr_watch/watch.py', "get('interval_seconds', "),
    ('watch.renotify_seconds', 'services/pr_watch/watch.py', "get('renotify_seconds', "),
    ('watch.poll_error_limit', 'services/pr_watch/watch.py', "get('poll_error_limit', "),
    ('watch.idle_no_report_seconds', 'services/pr_watch/health.py', "get('idle_no_report_seconds', "),
    ('watch.processing_stall_seconds', 'services/pr_watch/health.py', "get('processing_stall_seconds', "),
)


class SettingsFilesTest(unittest.TestCase):
    def test_every_value_is_that_of_main_before_toml(self):
        for new, old in (('workplace.toml', 'settings_before_toml.json'),
                         ('workplace.local.example.toml', 'settings_example_before_toml.json')):
            before = json.loads((ROOT / 'tests' / 'shared' / old).read_text())
            before.pop('_about', None)      # the comment at the head of the file now
            now = tomllib.loads((ROOT / new).read_text())
            self.assertEqual(*(json.dumps(settings, indent=1, sort_keys=True) for settings in (now, before)), new)

    def test_the_defaults_in_the_code_are_the_shipped_values(self):
        shipped = tomllib.loads((ROOT / 'workplace.toml').read_text())
        for setting, file, words in DEFAULTS:
            default = re.search(re.escape(words) + r"('[^']*'|\d+|True|\[[^]]*\])", (ROOT / file).read_text())[1]
            self.assertEqual(ast.literal_eval(default), dotted(shipped, setting), (setting, file))

    def test_a_kit_with_only_the_old_file_stops_and_names_the_command(self):
        kit = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, kit)
        for name, there in (('workplace.json', 'are not here'), ('workplace.local.json', 'are not here'),
                            ('workplace.toml', 'only workplace.local.json')):   # the old files, then the new shared one
            (kit / name).write_text('mode = "act"' if name.endswith('toml') else '{"mode": "observe"}')
            with self.assertRaisesRegex(SystemExit, f'^configuration_error: .*{there}\n.*`bin/devloop workplace conv'):
                load(str(kit))
        (kit / 'workplace.local.toml').write_text('paused = true')
        self.assertEqual([load(str(kit))[name] for name in ('mode', 'paused')], ['act', True])     # only TOML is read
