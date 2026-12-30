#!/usr/bin/env python3
"""The one leak check for every public body (PR review, comment, issue, check summary) and for
the kit itself before it is published.

  devloop leak_check FILE [FILE ...]     prints CLEAN, or one `HIT <kind> <file> line=<n>` per hit
                                         (never the matched text) and exits 1

Kinds: local home paths, private and carrier-grade NAT IPv4 addresses, GitHub tokens,
Paca API keys, private keys, JWTs, and e-mail addresses other than GitHub noreply ones.
"""
import sys

from shared.leaks import scan_text


def main():
    paths = sys.argv[1:]
    if not paths:
        sys.exit('usage: devloop leak_check FILE [FILE ...]')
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
