#!/usr/bin/env python3
"""The Analyst's clone of the repository, on the machine where its CLI, Claude Code, runs. Nobody works in it: the
Analyst reads the code there, and a hook of Claude Code keeps it at the newest commit.

  devloop analyst_clone make --repository ADDRESS --folder PATH
                          a person, once: makes the folder in which the Analyst's Claude Code is started, with its
                          project settings and, in clone/, the clone. A folder with something in it is refused
  devloop analyst_clone update --folder PATH
                          the hook, before each message of a person: brings the clone to the newest commit of the
                          origin's default branch, and throws everything else in it away. It prints one line for the
                          Analyst: the commit and the branch, or that the code may be old and the commit it is from

It reads no settings of the kit. The update never asks for a password, so the machine needs access to the repository
that works without a question; `make` asks for none either, and fails where the update would.

The update ends with exit status 0 whatever happened, also when it refuses a folder that `make` did not make: Claude
Code gives the line to the Analyst only then.
"""
import argparse
import signal
import sys

from commands.analyst_folder.make_folder import make_folder
from commands.analyst_folder.update_clone import update_clone


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='form', required=True)
    make = sub.add_parser('make')
    make.add_argument('--repository', required=True)
    make.add_argument('--folder', required=True)
    sub.add_parser('update').add_argument('--folder', required=True)
    args = ap.parse_args()
    # Claude Code ends a hook when the person interrupts it: as an exception that stops git too.
    signal.signal(signal.SIGTERM, lambda number, _: sys.exit(128 + number))
    if args.form == 'make':
        make_folder(args.repository, args.folder)
    else:
        update_clone(args.folder)
