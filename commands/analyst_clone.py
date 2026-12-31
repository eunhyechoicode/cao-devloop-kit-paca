#!/usr/bin/env python3
"""The Analyst's clone of the repository, on the machine where its CLI, Claude Code, runs. Nobody works in it: the
Analyst reads the code there, and a hook of Claude Code keeps it at the newest commit.

  devloop analyst_clone make --repository ADDRESS --folder PATH
                          a person, once: makes the folder in which the Analyst's Claude Code is started, with its
                          project settings, the server of the search in .mcp.json and, in clone/, the clone. A folder
                          with something in it is refused, and so is a path with `${` in it, where Claude Code would
                          put a variable. Then it starts the program semble once, which loads its model from the web.
                          When that does not work, a line says why, and the folder is made all the same. It installs
                          nothing
  devloop analyst_clone update --folder PATH
                          the hook, before each message of a person: brings the clone to the newest commit of the
                          origin's default branch, and throws everything else in it away. It prints one line for the
                          Analyst: the commit and the branch, or that the code may be old and the commit it is from
  devloop analyst_clone check --folder PATH
                          a person, as the user and with the environment of the Analyst's Claude Code: a line for each
                          hook that would run in the folder besides the kit's own, for each plugin that would be loaded
                          there, as it may bring hooks, for each limit of the project settings that does not hold, and
                          for what is missing or changed in the set-up of the search or turns it off; then how many.
                          Exit status 1 if there is one, else 0
  devloop analyst_clone search --folder PATH
                          the Analyst's Claude Code, which starts it: an MCP server over stdio with one tool, which
                          finds places in the clone's code with the program semble and only reads

It reads no settings of the kit. The update never asks for a password, so the machine needs access to the repository
that works without a question; `make` asks for none either, and fails where the update would.

The update ends with exit status 0 whatever happened, also when it refuses a folder that `make` did not make: Claude
Code gives the line to the Analyst only then.

The settings allow the tool of the search and no other one. By Claude Code's documentation that counts only once a
person has trusted the folder, in the question that Claude Code asks when it is started there in a terminal; until then
it may ask before a search.

The first word of a line of the check says where to look: in the settings of the USER, the PROJECT settings or its
.mcp.json, the LOCAL ones of the project, the MANAGED ones of an organization, or at a PLUGIN. No line repeats what a
hook or a server runs: it could hold a key. The check sees only these files and folders of plugins: no option of the
command line, no settings that a server or the management of the machine gives, and no hook in the file of a skill or a
subagent.
"""
import argparse
import signal
import sys

from commands.analyst_folder.check_folder import check_folder
from commands.analyst_folder.make_folder import make_folder
from commands.analyst_folder.search_server import serve_search
from commands.analyst_folder.update_clone import update_clone


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='form', required=True)
    make = sub.add_parser('make')
    make.add_argument('--repository', required=True)
    make.add_argument('--folder', required=True)
    for form in ('update', 'check', 'search'):
        sub.add_parser(form).add_argument('--folder', required=True)
    args = ap.parse_args()
    # Claude Code ends a hook when the person interrupts it, and a server with the session: as an exception that stops
    # git and semble too.
    signal.signal(signal.SIGTERM, lambda number, _: sys.exit(128 + number))
    if args.form == 'make':
        return make_folder(args.repository, args.folder)
    if args.form == 'check':
        return check_folder(args.folder)
    if args.form == 'search':
        return serve_search(args.folder)
    update_clone(args.folder)
