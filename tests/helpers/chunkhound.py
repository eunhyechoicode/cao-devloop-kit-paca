"""Stands in for ChunkHound, which no test starts: a program on a PATH of the test's own, beside git. It leaves the same
files in the folder, and prints what the test says. It does not show what the real one does."""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from shared.kit_folder import KIT_FOLDER
from shared.team.roles import TeamRole

KEY = 'zq7-a-key-in-the-output'
COMPLETE = 'Processing Complete\nProcessed: 3 files\nErrors: 0 files\nTotal chunks: 9\n'
OTHER_CHUNKHOUND = '''import fcntl, json, os, sys, time
with open({given!r}, 'a') as file:
    print(json.dumps([os.getcwd(), sys.argv[1:], os.environ.get('CHUNKHOUND_EMBEDDING__API_KEY')]), file=file)
os.makedirs('.chunkhound/db', exist_ok=True)
for name in ('.chunkhound/db/chunks.db', '.chunkhound.json'): open(name, 'w').close()
print({key!r}, flush=True)
print({key!r}, file=sys.stderr, flush=True)
{then}
print({printed!r}, end='')
sys.exit({status})
'''


class ChunkHoundCase(unittest.TestCase):
    """The kit's settings with ChunkHound for no role: a test gives it to some, with has_chunkhound()."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.folder)
        self.given, self.program = self.folder / 'given', self.folder / 'bin' / 'chunkhound'
        self.program.parent.mkdir()
        (self.program.parent / 'git').symlink_to(shutil.which('git'))
        self.cfg = tomllib.loads((KIT_FOLDER / 'workplace.toml').read_text(encoding='utf-8'))
        self.cfg['state_dir'] = str(self.folder / 'state')
        self.other_chunkhound()
        patch = mock.patch.dict(os.environ, {'PATH': str(self.program.parent), 'CHUNKHOUND_EMBEDDING__API_KEY': KEY})
        patch.start()
        self.addCleanup(patch.stop)

    def has_chunkhound(self, **clones):
        """ChunkHound is switched on for these roles, by their names in TeamRole, each with the path of its clone."""
        paths = {TeamRole[name]: str(path) for name, path in clones.items()}
        self.cfg['clones'] = dict.fromkeys(TeamRole, '') | paths
        self.cfg['agent_tools'].update(enabled=True, chunkhound={'enabled': True, 'roles': list(paths)})

    def make_clone(self, name, **files):
        """`gitignore` is the text of its .gitignore, which is committed."""
        clone = self.folder / name
        self.git(self.folder, 'init', '--quiet', str(clone))
        for file, text in files.items():
            (clone / f'.{file}').write_text(text)
        self.git(clone, 'add', '.')
        self.git(clone, '-c', 'user.name=x', '-c', 'user.email=x@example.com', '-c', 'commit.gpgsign=false', 'commit',
                 '--quiet', '--allow-empty', '-m', 'x')
        return clone

    def git(self, folder, *args):
        return subprocess.run(['git', *args], cwd=folder, check=True, capture_output=True, text=True).stdout

    def other_chunkhound(self, printed=COMPLETE, status=0, then=''):
        """`then` is Python code, which runs before it prints the rest."""
        code = self.folder / 'stand_in.py'
        code.write_text(OTHER_CHUNKHOUND.format(given=str(self.given), key=KEY, then=then, printed=printed,
                                                status=status))
        python = shlex.join([sys.executable, '-I', str(code)])      # its path may have a space, which `#!` cannot have
        self.program.write_text(f'#!/bin/sh\nexec {python} "$@"\n')
        self.program.chmod(0o755)

    def given_to_chunkhound(self):
        """For each start: [its working folder, its arguments, the key]. The next call gives only what comes after."""
        if not self.given.exists():
            return []
        lines = self.given.read_text().splitlines()
        self.given.unlink()
        return [json.loads(line) for line in lines]
