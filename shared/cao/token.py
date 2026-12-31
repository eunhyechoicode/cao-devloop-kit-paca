"""Reads the token of the CAO server. Library only."""
import os

from shared.line_breaks import with_lf_line_breaks
from shared.private_file import read_private
from shared.settings import dotted


def read_token_file(path):
    """The bytes of the file that cao.token_env_file names, none when it is not there. The text of an OSError is always
    the same and has no path, because it can get into an alert on GitHub."""
    if not os.path.exists(path):
        return b''
    try:
        return read_private(path)
    except OSError:
        raise OSError('cao.token_env_file cannot be read or is open to group or others; it needs mode 0600 and the '
                      'user who runs the kit as its owner') from None


def cao_token(cfg):
    """The CAO server token, from the named env var or from an env file that only its owner can read. Never printed."""
    name = dotted(cfg, 'cao.token_env') or 'CAO_AUTH_LOCAL_TOKEN'
    if os.environ.get(name):
        return os.environ[name]
    path = dotted(cfg, 'cao.token_env_file')
    if not path:
        return ''
    for line in with_lf_line_breaks(read_token_file(path).decode()).split('\n'):
        line = line.strip()
        if line.startswith(name + '='):
            return line.split('=', 1)[1].strip().strip('"').strip("'")
    return ''
