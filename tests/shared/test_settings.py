"""The settings in TOML against main's settings before TOML, how they are read, and what the check refuses.
settings_before_toml.json and settings_example_before_toml.json are what the kit shipped as JSON, unchanged: no program
reads them. They and the two tests that compare with them go when the settings are done."""
import ast
import json
import re
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

from commands.workplace import by_path, toml_text
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.settings import MAY_BE_MISSING, SETTINGS, dotted, load, problems, toml_name

# A setting for which the code has a default of its own, the file, and the code's words before the default.
DEFAULTS = (
    ('cao.api', 'shared/cao/api.py', "'cao.api') or "),
    ('cao.api', 'commands/team.py', "'cao.api') or "),
    ('cao.token_env', 'shared/settings.py', "'cao.token_env') or "),
    ('cao.token_env', 'commands/team.py', "'cao.token_env') or "),
    ('cao.token_env', 'commands/workplace.py', "'cao.token_env') or "),
    ('cao.session', 'commands/team.py', "'cao.session') or "),
    ('cao.group', 'commands/team.py', "'cao.group') or "),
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


# A setting, values that are right and values that are not: each kind of row, and what is special about one setting.
VALUES = (
    ('repo', ['a/b'], ['a', 'a/b/c', 'https://example.com/a/b', '']),
    ('base_branch', ['x'], ['', '  ', 1]),
    ('mode', ['act', 'observe'], ['obsevre', 'Act', '', True]),
    ('paused', [True, False], ['false', '', 0, 1]),
    ('cao.api', ['http://127.0.0.1:65535', 'HTTP://a', 'Http://a', 'http://a/b@c', ''],
     ['127.0.0.1:9889', 'http://a:65536', 'http://b@a', 'http://b:c@a/']),
    ('cao.group', [[], ['a', 'b']], ['a', ['']]),
    ('paca.url', ['https://a:65535'], ['https://a:65536', 'HTTPS://a', 'https://a/b@c']),
    ('github_app.app_id', ['', '12', 12], [True, 1.5]),
    ('paca_receiver.port', [1, 65535], [0, 65536, 2 ** 63, 9890.0, True, '9890']),
    ('paca_receiver.address', ['0.0.0.1', '255.249.199.10'], ['256.0.0.1', '1.2.3', '01.2.3.4', '1.2.3.4\n']),
    ('merge_policy.default', ['auto'], ['never', '']),
    ('merge_policy.require_current_head', [True], [False, 'true']),
    ('merge_policy.approvers', [[], ['dana']], ['dana']),
    ('clones.filter', ['/a', '~/a', ''], ['a']),
    ('checks.ci', ['x', ''], [1]),
    ('checks.final', ['x'], ['']),
    ('agent_tools.semble.roles', [[], ['filter']], [['conductor'], 'filter']),
    ('limits.pr_fix_rounds', [0, 2 ** 63 - 1, 2 ** 63], [-1, 1.0, '1']),
    ('limits.max_changed_lines', [1, 2 ** 63 - 1, 2 ** 63], [0, '1500']),
    ('team.filter.provider', ['claude_code', 'codex'], ['claude', '']),
    ('team.filter.effort', ['', 'max'], ['High', 'ultra', 1]),
    ('team.reviewer.effort', ['', 'ultra'], ['X-High']),
    ('watch.notify_command', ['', 'a\nb'], [['a']]),
)


class SettingsCheckTest(unittest.TestCase):
    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.kit)
        self.shared = (ROOT / 'workplace.toml').read_text()

    def errors(self, local, board=True):
        """What the check says to these settings of a machine."""
        (self.kit / 'workplace.toml').write_text(self.shared)
        (self.kit / 'workplace.local.toml').write_text(toml_text(local))
        return problems(load(str(self.kit)), board)[0]

    def with_value(self, path, value):
        for key in reversed(path):
            value = {key: value}
        return self.errors(value)

    def test_the_table_and_the_shipped_file_have_the_same_settings_in_the_same_order(self):
        table, shipped = (list(by_path(settings)) for settings in (SETTINGS, tomllib.loads(self.shared)))
        self.assertEqual([path for path in table if path in shipped], shipped)
        self.assertEqual({path[-1] for path in table if path not in shipped}, set(MAY_BE_MISSING))
        self.assertEqual(self.errors({}), [])

    def test_each_kind_of_value(self):
        for name, right, wrong in VALUES:
            for value in right:
                self.assertEqual(self.with_value(name.split('.'), value), [], (name, value))
            for value in wrong:
                line, = self.with_value(name.split('.'), value)
                self.assertRegex(line, rf'^{name} must be .+ \(workplace\.local\.toml\)$', value)
        self.assertEqual(self.with_value(['mode'], 'obsevre'),
                         ['mode must be "act" or "observe", not \'obsevre\' (workplace.local.toml)'])

    def test_a_value_of_a_wrong_type_stops_no_reading_and_is_never_repeated(self):
        """All settings get the value at once, then each table alone. Only a wrong mode or provider is shown."""
        def filled(rows):
            return {key: filled(row) if isinstance(row, dict) else value for key, row in rows.items()}
        tables = {path[:end] for path in by_path(SETTINGS) for end in range(1, len(path))}
        for value in ('zq7 /srv/zq7.key', 'https://zq7.example.com/?zq7', ['zq7'], 47117, 0.47117, True, {}):
            lines = self.errors(filled(SETTINGS))
            self.assertGreater(len(lines), 60)
            for line in lines + [line for path in tables if value != {} for line in self.with_value(path, value)]:
                shown = isinstance(value, str) and line.split()[0].rpartition('.')[2] in ('mode', 'provider')
                self.assertEqual(('zq7' in line, '47117' in line), (shown, False), line)

    def test_with_the_board_off_its_unknown_keys_are_named_and_its_wrong_values_are_not(self):
        paca = {'enabled': False, 'enabeld': True, 'url': 'x', 'mcp': {'runer': 'x', 'version': 'x'}}
        errors = self.errors({'paca': paca, 'paca_receiver': {'prot': 1, 'port': 'x'}}, board=False)
        self.assertEqual([line.partition(' is no setting of this kit')[0] for line in errors],
                         ['paca.enabeld', 'paca.mcp.runer', 'paca_receiver.prot'])

    def test_a_key_that_is_missing_or_unknown_is_named_with_its_file(self):
        self.shared = re.sub('^(poll_error_limit|template) = .*\n', '', self.shared, flags=re.M)
        self.assertEqual(self.errors({}),
                         ['watch.poll_error_limit is missing: it must be a whole number from 1 (workplace.toml)'])
        self.shared = (ROOT / 'workplace.toml').read_text().replace('url = ""', 'ulr = ""', 1)
        self.assertEqual([line.split(':')[0] for line in self.errors({})],
                         ['paca.ulr is no setting of this kit', 'paca.url is missing'])
        self.shared = (ROOT / 'workplace.toml').read_text()
        for path, known in ((('pausd',), 'repo, owner_login'), (('paca.url',), 'repo, owner_login'),
                            (('state_dir',), 'repo, owner_login'), (('paca', 'mcp', 'runer'), 'runner, package'),
                            (('clones', 'analyst'), 'conductor, developer'), (('team', 'filter', 'efort'), 'profile, '),
                            (('agent_tools', 'grepper'), 'enabled, semble')):
            line, = self.with_value(path, 'x')
            self.assertEqual(line.partition(known)[0], f'{toml_name(path)} is no setting of this kit: delete it, or '
                                                       'correct its name; known here: ')
            self.assertEqual(line.rpartition(' ')[2], '(workplace.local.toml)')
