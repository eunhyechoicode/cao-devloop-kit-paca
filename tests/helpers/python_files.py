"""The Python files of the repository, each as its syntax tree, for the tests that read the code itself."""
import ast
import subprocess
from pathlib import Path

from shared.kit_folder import KIT_FOLDER as ROOT

LAUNCHER = Path('bin/devloop')          # it is Python too, but nothing can import it

listed = subprocess.run(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '*.py', LAUNCHER],
                        cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
TREES = {Path(name): ast.parse((ROOT / name).read_text(encoding='utf-8'))
         for name in sorted(set(listed)) if (ROOT / name).exists()}
