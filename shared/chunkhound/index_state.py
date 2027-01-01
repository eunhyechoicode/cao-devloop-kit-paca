"""What the kit keeps about the index of each clone, in state/chunkhound/: a lock, and a mark while the index has gaps.
A clone is named by its real folder, with every link followed. Library only."""
import fcntl
import hashlib
import os
from contextlib import contextmanager

from shared.write_file import write_in_one_step


class IndexInUse(Exception):
    """Another command of the kit makes this index now."""


def state_path(cfg, clone, ending):
    return os.path.join(cfg['state_dir'], 'chunkhound', hashlib.sha256(os.fsencode(clone)).hexdigest() + ending)


@contextmanager
def index_locked(cfg, clone):
    """Only one command of the kit at a time works on the index of this clone; a second one does not wait. Gives the
    open file: a program that inherits it keeps the lock when this command is ended before it."""
    path = state_path(cfg, clone, '.lock')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise IndexInUse from None
        try:
            yield lock
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def is_marked_with_gaps(cfg, clone):
    """That the mark is there is enough: one that cannot be read counts too."""
    return os.path.lexists(state_path(cfg, clone, '.gaps'))


def mark_with_gaps(cfg, clone):
    write_in_one_step(state_path(cfg, clone, '.gaps'), f'{clone}\n')    # the name of the file does not say which clone


def remove_mark(cfg, clone):
    os.unlink(state_path(cfg, clone, '.gaps'))
