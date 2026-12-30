#!/usr/bin/env python3
"""Prints what of the kit is connected how: each entry of shared/connections.py, with the values of its settings.

  devloop connections               one block for each connection
  devloop connections --markdown    the table of docs/connections.md; that page has the values the kit is shipped with

Of the settings it prints only those that an entry names, which are times: no address, no key and no path of a file.
"""
import argparse

from shared.connections import CONNECTIONS
from shared.settings import dotted, load

# Each field of a Connection, in the order in which it is shown.
HEADINGS = {'opened_by': 'From', 'to': 'To', 'way': 'Way', 'started_by': 'Started by', 'how_often': 'How often',
            'settings': 'Settings', 'time_limit': 'Fixed time limit', 'on_failure': 'When it fails', 'files': 'Files'}


def connection_rows(cfg):
    """The texts of each connection, one for each heading."""
    for connection in CONNECTIONS:
        values = ', '.join(f'{name} = {dotted(cfg, name)}' for name in connection.settings)
        texts = {**vars(connection), 'settings': values or 'none', 'files': ', '.join(connection.files)}
        yield [str(texts[field]) for field in HEADINGS]


def markdown_table(cfg):
    rows = [HEADINGS.values(), ['---'] * len(HEADINGS), *connection_rows(cfg)]
    return '\n'.join(f"| {' | '.join(row)} |" for row in rows)


def text_blocks(cfg):
    return '\n\n'.join('\n'.join(f'{heading + ":":18}{text}' for heading, text in zip(HEADINGS.values(), row))
                       for row in connection_rows(cfg))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--markdown', action='store_true')
    args = ap.parse_args()
    print(markdown_table(load()) if args.markdown else text_blocks(load()))
