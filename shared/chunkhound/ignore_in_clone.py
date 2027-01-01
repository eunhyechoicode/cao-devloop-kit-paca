"""Has git ignore what ChunkHound leaves in a clone, in that clone alone. Nothing of it is committed. Library only."""
import os
import subprocess
from pathlib import Path

LEFT_BY_CHUNKHOUND = ['.chunkhound/', '.chunkhound.json']     # in the folder that is indexed


def why_git_does_not_ignore(clone):
    """Puts the lines into the clone's own exclude file, and asks git whether they work: a .gitignore counts more, and
    can take the names back in. None when git ignores both, else the reason."""
    exclude_file = output_of_git(clone, 'rev-parse', '--git-path', 'info/exclude')
    if exclude_file is None:
        return 'git finds no clone there'
    add_missing_lines(Path(clone, os.fsdecode(exclude_file.removesuffix(b'\n'))))
    # Once git ignores the folder itself, no line can take in what is inside. Git is asked about that, so it has to be
    # there; while it is empty git does not show it.
    Path(clone, '.chunkhound').mkdir(exist_ok=True)
    names = [line.removesuffix('/') for line in LEFT_BY_CHUNKHOUND]
    ignored = output_of_git(clone, 'check-ignore', *names) or b''
    if ignored.decode().splitlines() != names:
        return 'git would not ignore what ChunkHound leaves there'
    return None


def output_of_git(clone, *args):
    """None when git fails. It looks at this folder only, and not for a repository around it."""
    done = subprocess.run(['git', '-C', clone, '--git-dir=.git', '--work-tree=.', *args], capture_output=True)
    return None if done.returncode else done.stdout


def add_missing_lines(exclude_file):
    text = exclude_file.read_bytes() if exclude_file.exists() else b''
    missing = [line for line in map(str.encode, LEFT_BY_CHUNKHOUND) if line not in text.splitlines()]
    if not missing:
        return
    exclude_file.parent.mkdir(exist_ok=True)
    with open(exclude_file, 'ab') as file:
        line_break = b'' if text[-1:] in (b'', b'\n') else b'\n'
        file.write(line_break + b'\n'.join(missing) + b'\n')
