"""Finds what must not be published in a text: the kinds that commands/leak_check.py names. Library only."""
import re
from enum import StrEnum


class SecretKind(StrEnum):
    """The kinds that are secrets. The others in PATTERNS only say where or who."""
    GITHUB_TOKEN = 'github_token'
    PACA_KEY = 'paca_key'
    PRIVATE_KEY = 'private_key'
    JWT = 'jwt'


# A token or a key counts whatever stands before it: `TOKEN_`, or the n of an escaped line break.
PATTERNS = [
    ('home_path', re.compile(r'(?<![\w.])/(?:home|Users)/(?!your-|<|\{)[A-Za-z0-9._-]+/')),
    ('private_ip', re.compile(
        r'\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))'
        r'\.\d{1,3}\.\d{1,3}\b')),
    (SecretKind.GITHUB_TOKEN.value, re.compile(r'(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})')),
    (SecretKind.PACA_KEY.value, re.compile(r'paca_[0-9a-f]{20,}')),   # Paca makes `paca_` and 64 of these characters
    (SecretKind.PRIVATE_KEY.value, re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----')),
    (SecretKind.JWT.value, re.compile(r'eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.')),
    ('email', re.compile(r'\b[A-Za-z0-9._%+-]+@(?!users\.noreply\.github\.com\b|example\.(?:com|org)\b|anthropic\.com\b)'
                         r'[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')),
]
# A whole private key: its BEGIN, and all up to its END, or up to the end of a text that breaks off before that.
PRIVATE_KEY_BLOCK = re.compile(
    r'(-----BEGIN [A-Z ]*PRIVATE KEY-----).*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)', re.DOTALL)


def scan_text(text):
    """[(kind, number of the line)], never the text that was found."""
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        for kind, pattern in PATTERNS:
            if pattern.search(line):
                hits.append((kind, number))
    return hits
