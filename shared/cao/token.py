"""Reads the token of the CAO server. Library only."""
import os

from shared.settings import dotted


def cao_token(cfg):
    """The CAO server token, from the named env var or from an env file. Never printed."""
    name = dotted(cfg, 'cao.token_env') or 'CAO_AUTH_LOCAL_TOKEN'
    if os.environ.get(name):
        return os.environ[name]
    path = dotted(cfg, 'cao.token_env_file')
    if path and os.path.exists(path):
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if line.startswith(name + '='):
                    return line.split('=', 1)[1].strip().strip('"').strip("'")
    return ''
