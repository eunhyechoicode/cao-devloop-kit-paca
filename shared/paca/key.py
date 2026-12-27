"""Reads the key of a service account of Paca. Library only."""
import re

from shared.paca.api import PacaError
from shared.private_file import read_private


def read_key(path):
    key = read_private(path).decode('ascii', 'replace')
    # Anything else would end up in the text of http.client's own error.
    if not re.fullmatch(r'[!-~]+', key):
        raise PacaError(0, f'{path} does not hold one key')
    return key
