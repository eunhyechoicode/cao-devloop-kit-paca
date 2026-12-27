"""Reads a file that holds a key or a secret. Library only."""
import os

# For a time: this file is for everybody, but its error is the one of the client for Paca, which every caller handles.
from shared.paca.api import PacaError


def read_private(path):
    """The bytes of a file that nobody but its owner can read, without the space around them."""
    try:
        with open(path, 'rb') as fh:
            if os.fstat(fh.fileno()).st_mode & 0o077:
                raise PacaError(0, f'{path} is open to group or others; it needs mode 0600')
            return fh.read().strip()
    except OSError as exc:
        raise PacaError(0, f'cannot read {path}: {exc.strerror}') from None
