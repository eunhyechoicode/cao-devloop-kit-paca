"""The mark of the Analyst's clone: a file in its .git that only `devloop analyst_clone make` writes, with the path of
the clone in it. The update and the search work on no clone without it, and take their lock on it.

It is in .git because it has to belong to the clone that is cleaned, and neither git's cleaning nor `git clone` takes it
along. The path in it tells the clone from a copy of the whole folder. As the update only opens it, a folder that is
refused gets no file."""
import os
from pathlib import Path

MARK = '.git/devloop-analyst-clone'


def clone_in(folder):
    return Path(folder).resolve() / 'clone'


def write_mark(clone):
    (clone / MARK).write_bytes(os.fsencode(clone))


def open_mark(clone):
    """The open file, or None when `make` did not make this clone."""
    try:
        mark = open(clone / MARK, 'rb')
    except OSError:
        return None
    if mark.read() == os.fsencode(clone):
        return mark
    mark.close()
    return None
