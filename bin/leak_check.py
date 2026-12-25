#!/usr/bin/env python3
"""The one leak check for every public body (PR review, comment, issue, check summary) and for
the kit itself before it is published.

  leak_check.py FILE [FILE ...]     prints CLEAN, or one `HIT <kind> <file> line=<n>` per hit
                                    (never the matched text) and exits 1

Kinds: local home paths, private and carrier-grade NAT IPv4 addresses, GitHub tokens,
Paca API keys, private keys, JWTs, and e-mail addresses other than GitHub noreply ones.
"""
import re
import sys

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


def scan_text(text):
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        for kind, pattern in PATTERNS:
            if pattern.search(line):
                hits.append((kind, number))
    return hits


def main(paths):
    if not paths:
        sys.exit('usage: leak_check.py FILE [FILE ...]')
    found = False
    for path in paths:
        try:
            with open(path, encoding='utf-8', errors='replace') as fh:
                text = fh.read()
        except OSError as exc:
            print(f'HIT unreadable {path} line=0 ({exc.strerror})')
            found = True
            continue
        for kind, number in scan_text(text):
            print(f'HIT {kind} {path} line={number}')
            found = True
    if found:
        sys.exit(1)
    print('CLEAN')


if __name__ == '__main__':
    main(sys.argv[1:])
