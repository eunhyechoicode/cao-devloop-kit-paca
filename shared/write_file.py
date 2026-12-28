"""Writes a file so that nobody finds a part of it there. Library only."""
import os
import secrets
from contextlib import suppress


def write_in_one_step(path, text, mode=0o666):
    """The text goes into a new file beside `path`, which then takes its place: a reader finds the old text or the new
    one. When it fails, `path` is as it was and nothing is left. The file has `mode` without the bits of the umask, not
    the mode of the old one, and a link at `path` is replaced."""
    beside = f'{path}.{secrets.token_hex(8)}.tmp'       # its own for each write: two programs may write one file
    file = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with open(file, 'w', encoding='utf-8') as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(beside, path)
    except BaseException:
        with suppress(FileNotFoundError):       # a stop just after the replace
            os.unlink(beside)
        raise
