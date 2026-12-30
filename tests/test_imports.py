"""The one form of import in every Python file of the repository: `from shared.store import Store`, the whole name from
the kit's folder on, and not `import shared.store`. Only that folder of the kit is ever on the search path, so
tests/commands/ cannot be taken for commands/. A file that moves needs nothing here: from then on its old name is
unknown, and what it defines is imported from its new place only."""
import ast
import json
import subprocess
import sys
import unittest
from pathlib import Path

from shared.kit_folder import KIT_FOLDER as ROOT

PACKAGES = ('agents', 'commands', 'services', 'setup', 'shared', 'tests')     # the folders with Python files
LAUNCHER = Path('bin/devloop')          # it is Python too, but nothing can import it
KIT_LINE = 'sys.path.insert(0, str(Path(__file__).resolve().parents[1]))'     # how it finds the kit's folder
LOADERS = {'runpy', 'importlib'}    # they load a file by its path or by a text, so it could be loaded a second time

listed = subprocess.run(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '*.py', LAUNCHER],
                        cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
TREES = {Path(name): ast.parse((ROOT / name).read_text(encoding='utf-8'))
         for name in sorted(set(listed)) if (ROOT / name).exists()}
# The one name by which each file is imported.
MODULES = {'.'.join(path.with_suffix('').parts): path for path in TREES
           if path.name != '__init__.py' and path != LAUNCHER}


def imports(path):
    """(line, module, names taken from it) of each import in a file, also of one inside a function."""
    for node in ast.walk(TREES[path]):
        if isinstance(node, ast.Import):
            for name in [alias.name for alias in node.names]:    # `import shared.x` is no form that is_known() knows
                yield node.lineno, f'import {name}' if name.startswith(PACKAGES) else name, []
        if isinstance(node, ast.ImportFrom):
            yield node.lineno, '.' * node.level + (node.module or ''), [alias.name for alias in node.names]
        if isinstance(node, ast.Name) and node.id == '__import__':
            yield node.lineno, node.id, []


def patched(path):
    """(line, target) of each mock.patch('module.name'). A target that is no text is given as one that is not known."""
    for node in ast.walk(TREES[path]):
        called = ast.unparse(node.func) if isinstance(node, ast.Call) else ''
        if called == 'patch' or called.endswith('mock.patch'):      # Cao has a method patch, which is none
            target = node.args[0]
            yield node.lineno, target.value if isinstance(target, ast.Constant) else f'patch of {ast.unparse(target)}'


def is_known(module):
    return module in MODULES or module.split('.')[0] in sys.stdlib_module_names - LOADERS


class ImportTest(unittest.TestCase):
    def test_each_module_is_imported_by_its_one_name(self):
        """Not by the old name of a file that moved, not as `from shared import x`, not by a loader. Only the launcher
        has one, for what is called, and its table has these names too."""
        wrong = [f'{path}:{line} {module}' for path in TREES for line, module, _ in imports(path)
                 if not is_known(module) and (path, module) != (LAUNCHER, 'importlib')]
        self.assertEqual([ast.unparse(node) for node in ast.walk(TREES[LAUNCHER]) if isinstance(node, ast.Call)
                          and ast.unparse(node.func).endswith('import_module')], ['import_module(STARTS[name][0])'])
        starts, = [ast.literal_eval(node.value) for node in TREES[LAUNCHER].body if isinstance(node, ast.Assign)
                   and ast.unparse(node.targets[0]) == 'STARTS']
        wrong += [f'{LAUNCHER} {module}' for module, _ in starts.values() if module not in MODULES]
        for path in TREES:
            for line, target in patched(path):
                parts = target.split('.')
                if not any(is_known('.'.join(parts[:n])) for n in range(1, len(parts))):
                    wrong.append(f'{path}:{line} {target}')
        self.assertEqual(wrong, [])

    def test_a_name_is_imported_from_the_file_that_defines_it(self):
        """Not from another file that only imports it too, as the old place of the name may do. A patch of the name in
        such a file reaches only that file's own code, so only a test that imports the file may have one."""
        only_imported = {(module, name): place for module, path in MODULES.items() for _, place, names in imports(path)
                         if place.startswith(PACKAGES) for name in names}
        self.assertEqual([f'{path}:{line} {name} is in {only_imported[module, name]}, not in {module}'
                          for path in TREES for line, module, names in imports(path) for name in names
                          if (module, name) in only_imported], [])
        self.assertEqual([f'{path}:{line} the patch of {target} does not reach {only_imported[module, name]}'
                          for path in TREES for line, target in patched(path)
                          for module, _, name in [target.rpartition('.')] if (module, name) in only_imported
                          and module not in [used for _, used, _ in imports(path)]], [])

    def test_shared_imports_from_no_other_folder(self):
        """The others import from it."""
        self.assertEqual([f'{path} {module}' for path in TREES if path.parts[0] == 'shared'
                          for _, module, _ in imports(path)
                          if module.startswith(PACKAGES) and not module.startswith('shared.')], [])

    def test_no_command_or_service_imports_from_another_command(self):
        """What two of them need stands in shared/. A command and its own folder in commands/ are one."""
        found = [(path, line, module) for path in TREES if path.parts[0] in ('commands', 'services')
                 for line, module, _ in imports(path) if module.startswith('commands.')]

        def commands_with(file):
            """The commands that a file is part of: one directly in commands/ is a command itself, and one in a folder
            there is part of every file outside the folder that imports from it, which should be one command."""
            if file.parts[0] != 'commands':
                return set()
            if file.parent == Path('commands'):
                return {file}
            folder = file.parts[:2]
            return {path.with_suffix('') for path, _, module in found
                    if path.parts[:2] != folder and tuple(module.split('.')[:2]) == folder}

        self.assertEqual([f'{path}:{line} {module}' for path, line, module in found
                          if commands_with(path.with_suffix('')) != commands_with(Path(*module.split('.')))], [])

    def test_no_file_imports_from_a_test_file(self):
        """What several test files use stands in tests/helpers/."""
        self.assertEqual([f'{path}:{line} {module}' for path in TREES for line, module, _ in imports(path)
                          if module.startswith('tests.') and not module.startswith('tests.helpers.')], [])

    def test_only_the_launcher_changes_the_search_path(self):
        """It puts the kit's folder there, and for the tests their command does that."""
        used = [path for path in TREES for node in ast.walk(TREES[path])
                if isinstance(node, ast.Attribute) and ast.unparse(node) == 'sys.path']
        self.assertEqual(used, [LAUNCHER])
        self.assertIn(KIT_LINE, [ast.unparse(node) for node in TREES[LAUNCHER].body])

    def test_each_folder_on_the_way_to_a_file_has_an_init(self):
        """Without one, a package of the same name anywhere else in this Python wins over the kit's folder."""
        self.assertEqual({folder for path in MODULES.values() for folder in list(path.parents)[:-1]
                          if folder / '__init__.py' not in TREES}, set())

    def test_each_file_of_the_packages_can_be_loaded_first(self):
        """Two files that need each other may load in one order only, and the test below loads all in one order.
        tests/test_starts.py does this for the test files."""
        for module in [module for module, path in MODULES.items() if not path.name.startswith('test_')]:
            with self.subTest(module):
                done = subprocess.run([sys.executable, '-c', f'import {module}'], cwd=ROOT, capture_output=True,
                                      text=True)
                self.assertEqual(done.returncode, 0, done.stderr)

    def test_no_file_is_loaded_as_two_modules(self):
        """And each name that one file imports from another is there, also when the import is inside a function."""
        asked = sorted({(module, name) for path in TREES for _, module, names in imports(path) if module in MODULES
                        for name in names})
        code = (f'import json, sys\nimport {", ".join(MODULES)}\n'
                f'for module, name in {asked}:\n    getattr(sys.modules[module], name)\n'
                'print(json.dumps([[name, module.__file__] for name, module in sys.modules.items()'
                ' if getattr(module, "__file__", None)]))')
        done = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        names = {}
        for name, file in json.loads(done.stdout):
            names.setdefault(Path(file).resolve(), []).append(name)
        loaded = {file: found for file, found in names.items() if ROOT in file.parents}
        self.assertEqual(set(loaded), {ROOT / path for path in TREES if path != LAUNCHER})
        self.assertEqual([found for found in loaded.values() if len(found) > 1], [])


if __name__ == '__main__':
    unittest.main()
