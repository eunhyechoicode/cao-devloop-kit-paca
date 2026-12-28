"""The log of devloop-paca-receiver."""
import sys


def write_log(store, line):
    """A log that cannot be written, as on a full disk, must not end the board reader or an answer."""
    try:
        store.log(line)
    except OSError as exc:
        print(f'{line} (not in the log: {exc.strerror})', file=sys.stderr)
