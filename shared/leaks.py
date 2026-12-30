"""Finds what must not be published in a text: the kinds that commands/leak_check.py names. Library only."""
import re

# A token or a key counts whatever stands before it: `TOKEN_`, or the n of an escaped line break.
PATTERNS = [
    ('home_path', re.compile(r'(?<![\w.])/(?:home|Users)/(?!your-|<|\{)[A-Za-z0-9._-]+/')),
    ('private_ip', re.compile(
        r'\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))'
        r'\.\d{1,3}\.\d{1,3}\b')),
    ('github_token', re.compile(r'(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})')),
    ('paca_key', re.compile(r'paca_[0-9a-f]{20,}')),   # Paca makes `paca_` and 64 of these characters
    ('private_key', re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----')),
    ('jwt', re.compile(r'eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.')),
    ('email', re.compile(r'\b[A-Za-z0-9._%+-]+@(?!users\.noreply\.github\.com\b|example\.(?:com|org)\b|anthropic\.com\b)'
                         r'[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')),
]
SECRET_KINDS = {'github_token', 'paca_key', 'private_key', 'jwt'}    # who reads one can use it; the others are private


def scan_text(text):
    """[(kind, number of the line)], never the text that was found."""
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        for kind, pattern in PATTERNS:
            if pattern.search(line):
                hits.append((kind, number))
    return hits


def hide_secrets(text):
    """The text with a note in the place of each line in which one of the SECRET_KINDS is found."""
    secret_lines = {number for kind, number in scan_text(text) if kind in SECRET_KINDS}
    return ''.join('(a line with a secret was left out)\n' if number in secret_lines else f'{line}\n'
                   for number, line in enumerate(text.splitlines(), 1))
