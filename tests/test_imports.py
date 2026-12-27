"""The one form of import for the folders of PACKAGES, in every Python file of the repository: `from shared.store
import Store`, and not `import shared.store`. A file that moves there needs nothing here: from then on its bare name is
unknown, and what it defines is imported from its new place only."""
import ast
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ('shared', 'commands', 'services', 'setup')  # the folders that are imported with their name
LAUNCHER = Path('bin/devloop')          # it is Python too, but nothing can import it
# How a file that is started finds the kit's folder. The number says how many folders the file is below it.
KIT_LINE = 'sys.path.insert(0, str(Path(__file__).resolve().parents[{}]))'
LOADERS = {'runpy', 'importlib'}    # they load a file by its path or by a text, so it could be loaded a second time

listed = subprocess.run(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '*.py', LAUNCHER],
                        cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
TREES = {Path(name): ast.parse((ROOT / name).read_text(encoding='utf-8'))
         for name in sorted(set(listed)) if (ROOT / name).exists()}
# The one name by which each file is imported: in PACKAGES with its folders, everywhere else without them.
MODULES = {'.'.join(path.with_suffix('').parts) if path.parts[0] in PACKAGES else path.stem: path for path in TREES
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


def modules_that_reach_packages():
    found, new = set(), {module for module in MODULES if module.startswith(PACKAGES)}
    while new:
        found |= new
        new = {module for module, path in MODULES.items() if module not in found
               and any(used in found for _, used, _ in imports(path))}
    return found


def is_started(path):
    return path == LAUNCHER or path.stem.startswith('test_') or any(
        isinstance(node, ast.If) and ast.unparse(node.test) == "__name__ == '__main__'" for node in TREES[path].body)


def search_path_lines(path):
    """(line, statement, folder) of each sys.path.insert() in a file."""
    names = {'os': os, 'Path': Path, '__file__': str(ROOT / path)}
    for node in TREES[path].body:
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) in ('HERE', 'ROOT'):
            names[node.targets[0].id] = eval(ast.unparse(node.value), names)
    for node in ast.walk(TREES[path]):
        if isinstance(node, ast.Call) and ast.unparse(node.func) == 'sys.path.insert':
            yield node.lineno, ast.unparse(node), Path(eval(ast.unparse(node.args[1]), names)).resolve()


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

    def test_the_search_path_has_the_kit_and_never_a_folder_of_packages(self):
        """A file that is started puts the kit's folder there itself, before what it imports reaches PACKAGES. A file
        that is only imported does not, and a file of PACKAGES puts nothing there."""
        wrong, reach_packages = [], modules_that_reach_packages()
        for path in TREES:
            lines, form = list(search_path_lines(path)), KIT_LINE.format(len(path.parts) - 1)
            if len(lines) != sum(isinstance(node, ast.Attribute) and ast.unparse(node) == 'sys.path'
                                 for node in ast.walk(TREES[path])):
                wrong.append(f'{path} uses sys.path in another way than sys.path.insert(0, FOLDER)')
            wrong += [f'{path}:{line} changes the search path' for line, _, _ in lines if path.parts[0] in PACKAGES]
            wrong += [f'{path}:{line} puts {name}/ or a folder of it on the search path' for name in PACKAGES
                      for line, _, folder in lines if ROOT / name in (folder, *folder.parents)]
            wrong += [f'{path}:{line} is not {form}' for line, text, folder in lines if folder == ROOT and text != form]
            kit_lines = [line for line, _, folder in lines if folder == ROOT]
            if kit_lines and not is_started(path):
                wrong.append(f'{path}:{kit_lines[0]} is only imported: the file that is started has this line')
            reached = [line for line, module, _ in imports(path) if module in reach_packages]
            if reached and is_started(path) and not (kit_lines and kit_lines[0] < min(reached)):
                wrong.append(f'{path}:{min(reached)} reaches {PACKAGES} and has no line before it: {form}')
        self.assertEqual(wrong, [])

    def test_each_file_of_the_packages_can_be_loaded_first(self):
        """Two files that need each other may load in one order only, and the test below loads all in one order."""
        for module in [module for module in MODULES if module.startswith(PACKAGES)]:
            with self.subTest(module):
                done = subprocess.run([sys.executable, '-c', f'import {module}'], cwd=ROOT, capture_output=True,
                                      text=True)
                self.assertEqual(done.returncode, 0, done.stderr)

    def test_no_file_is_loaded_as_two_modules(self):
        """And each name that one file imports from another is there, also when the import is inside a function."""
        asked = sorted({(module, name) for path in TREES for _, module, names in imports(path) if module in MODULES
                        for name in names})
        folders = [str(ROOT), *sorted({str(ROOT / path.parent) for path in MODULES.values()
                                         if path.parts[0] not in PACKAGES})]
        code = (f'import json, sys\nsys.path[:0] = {folders}\nimport {", ".join(MODULES)}\n'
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
