"""Reads the token of the CAO server. Library only."""
import os

from shared.private_file import read_private
from shared.settings import dotted


def read_token_file(path):
    """The bytes of the file that cao.token_env_file names, none when it is not there. The text of an OSError has the
    setting's name in place of the path, because it can get into an alert on GitHub."""
    if not os.path.exists(path):
        return b''
    try:
        return read_private(path)
    except OSError as exc:
        raise OSError(str(exc).replace(path, 'cao.token_env_file')) from None


def cao_token(cfg):
    """The CAO server token, from the named env var or from an env file that only its owner can read. Never printed."""
    name = dotted(cfg, 'cao.token_env') or 'CAO_AUTH_LOCAL_TOKEN'
    if os.environ.get(name):
        return os.environ[name]
    path = dotted(cfg, 'cao.token_env_file')
    if not path:
        return ''
    for line in read_token_file(path).decode().splitlines():
        line = line.strip()
        if line.startswith(name + '='):
            return line.split('=', 1)[1].strip().strip('"').strip("'")
    return ''
