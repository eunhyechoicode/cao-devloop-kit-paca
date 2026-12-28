"""Reads a file that holds a key or a secret. Library only."""
import os


def read_private(path):
    """The bytes of a file that nobody but its owner can read, without the space around them. For any other file it
    raises an OSError with the reason as its text."""
    try:
        with open(path, 'rb') as fh:
            others = os.fstat(fh.fileno()).st_mode & 0o077
            content = b'' if others else fh.read().strip()
    except OSError as exc:
        raise OSError(f'cannot read {path}: {exc.strerror}') from None
    if others:
        raise OSError(f'{path} is open to group or others; it needs mode 0600')
    return content
