#!/usr/bin/env python3
"""Whether the text of a Story has the form that agents/analyst/story-format.md describes.

  devloop story_check [FILE]     the description as Markdown; without FILE it is read from standard input

Exit 0: prints FITS, and then the goal as --why and each criterion as --criterion, quoted for the shell: put them
        behind the other options of `devloop story open` as they are.
Exit 1: prints one line `UNFIT <part>: <what is wrong>` for each thing that is wrong.
Exit 2: FILE cannot be read.

It looks at the form only: the three parts are there and not empty, and the criteria are a list of single points. It
does not see the board, so it says nothing about the type, the links or the size, nor whether a criterion is a good one.
"""
import argparse
import shlex
import sys

from shared.story.story_format import read_goal_criteria_and_errors


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('file', nargs='?')
    path = ap.parse_args().file
    try:
        with open(path or 0, encoding='utf-8') as fh:       # 0 is standard input
            why, criteria, wrong = read_goal_criteria_and_errors(fh.read())
    except OSError as exc:
        ap.error(f'{path}: {exc.strerror}')
    for line in wrong:
        print('UNFIT', line)
    if wrong:
        sys.exit(1)
    print('FITS')
    print(' \\\n'.join([f'--why={shlex.quote(why)}'] + [f'--criterion={shlex.quote(c)}' for c in criteria]))
