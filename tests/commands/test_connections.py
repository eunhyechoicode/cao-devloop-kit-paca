"""`devloop connections`: what it prints of the list and of the settings, and that docs/connections.md has the same."""
import contextlib
import io
import os
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from commands.connections import main, markdown_table
from setup.update.toml_text import by_path, toml_text
from shared.connections import CONNECTIONS
from shared.kit_folder import KIT_FOLDER as ROOT

SHIPPED = tomllib.loads((ROOT / 'workplace.toml').read_text(encoding='utf-8'))
MARK = 'zq7-not-to-be-printed'


def with_marks(value, mark):
    """`value` with `mark` in place of each text in it."""
    if isinstance(value, dict):
        return {name: with_marks(inner, mark) for name, inner in value.items()}
    if isinstance(value, list):
        return [mark]
    return mark if isinstance(value, str) else value


class ConnectionsCommandTest(unittest.TestCase):
    def setUp(self):
        self.kit = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.kit)
        shutil.copy(ROOT / 'workplace.toml', self.kit)

    def printed(self, own_settings, *args):
        (self.kit / 'workplace.local.toml').write_text(own_settings, encoding='utf-8')
        out = io.StringIO()
        with mock.patch.dict(os.environ, {'DEVLOOP_KIT': str(self.kit)}), contextlib.redirect_stdout(out), \
                mock.patch('sys.argv', ['devloop connections', *args]):
            main()
        return out.getvalue()

    def test_each_connection_is_printed_with_the_values_of_this_installation(self):
        names = sorted({name for connection in CONNECTIONS for name in connection.settings})
        values = {name: 7001 + number for number, name in enumerate(names)}
        own_settings = '\n'.join(f'{name} = {value}' for name, value in values.items())
        blocks = self.printed(own_settings).split('\n\n')
        rows = self.printed(own_settings, '--markdown').splitlines()[2:]
        for shown in (blocks, rows):
            self.assertEqual(len(shown), len(CONNECTIONS))
            for connection, text in zip(CONNECTIONS, shown):
                with self.subTest(text):
                    for part in (connection.opened_by, connection.to, connection.way, connection.started_by,
                                 connection.how_often, connection.time_limit, connection.on_failure,
                                 *connection.files, *(f'{name} = {values[name]}' for name in connection.settings)):
                        self.assertIn(part, text)

    def test_no_text_of_the_settings_is_printed(self):
        """Each one is the path of a file here, and the file has the mark too: a key that is read would show."""
        file = self.kit / MARK
        file.write_text(MARK)
        own_settings = toml_text(with_marks(SHIPPED, str(file)))
        self.assertIn(('paca', 'key_file'), by_path(tomllib.loads(own_settings)))
        for args in ([], ['--markdown']):
            printed = self.printed(own_settings, *args)
            self.assertIn(f"watch.interval_seconds = {SHIPPED['watch']['interval_seconds']}", printed)
            self.assertNotIn(MARK, printed)

    def test_the_page_has_the_table_with_the_shipped_settings(self):
        page = (ROOT / 'docs' / 'connections.md').read_text(encoding='utf-8')
        table = '\n'.join(line for line in page.splitlines() if line.startswith('|'))
        self.assertEqual(table, markdown_table(SHIPPED), 'put the output of `bin/devloop connections --markdown`, made '
                         'without a workplace.local.toml, into docs/connections.md')

    def test_three_documents_point_to_the_page(self):
        for file, link in (('README.md', '(docs/connections.md)'), ('docs/paca.md', '(connections.md)'),
                           ('docs/guide-ko.md', '(connections.md)')):
            self.assertIn(link, (ROOT / file).read_text(encoding='utf-8'), file)


if __name__ == '__main__':
    unittest.main()
