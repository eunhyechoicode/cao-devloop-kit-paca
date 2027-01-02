"""What the kit keeps about the index of each clone: a lock in state/chunkhound/, a mark while the index has gaps,
and a mark that ChunkHound has an embedding provider there. The marks are in the git folder of the clone, where git
never shows them and where they go with the clone. A clone is named by its real folder, with every link followed.
Library only."""
import fcntl
import hashlib
import os
from contextlib import contextmanager

from shared.chunkhound.ignore_in_clone import path_in_git_folder
from shared.write_file import write_in_one_step


class IndexInUse(Exception):
    """Another command of the kit makes this index now."""


def printable(text):
    """`text` with each byte of a folder's name that is no UTF-8 written out, such as \\xff: print() refuses it."""
    return os.fsencode(text).decode(errors='backslashreplace')


def state_path(cfg, clone, ending):
    return os.path.join(cfg['state_dir'], 'chunkhound', hashlib.sha256(os.fsencode(clone)).hexdigest() + ending)


@contextmanager
def index_locked(cfg, clone):
    """Only one command of the kit at a time works on the index of this clone; a second one does not wait. Gives the
    open file: a program that inherits it keeps the lock when this command is ended before it. So only the closing of
    the file unlocks it."""
    path = state_path(cfg, clone, '.lock')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise IndexInUse from None
        yield lock


def path_of_gaps_mark(clone):
    """None when git finds no clone there."""
    return path_in_git_folder(clone, 'devloop-chunkhound-index-has-gaps')


def is_marked_with_gaps(mark):
    """That the mark is there is enough: one that cannot be read counts too."""
    return os.path.lexists(mark)


def mark_with_gaps(mark):
    write_in_one_step(mark, '')


def path_of_provider_mark(clone):
    """None when git finds no clone there."""
    return path_in_git_folder(clone, 'devloop-chunkhound-has-provider')


def is_marked_with_provider(clone):
    """Whether a run of the kit has shown that ChunkHound has an embedding provider, and none has failed since."""
    mark = path_of_provider_mark(clone)
    return mark is not None and os.path.lexists(mark)


def mark_with_provider(clone):
    write_in_one_step(path_of_provider_mark(clone), '')


def remove_provider_mark(clone):
    if mark := path_of_provider_mark(clone):
        mark.unlink(missing_ok=True)
