#!/usr/bin/env python3
"""Looks up a teammate's session in AgentsView, a program on this machine that keeps the sessions of all agents.

  devloop agentsview session search PATTERN [--since 14d] [--in messages] [--limit N] [--project NAME] [--regex]
                                            [--failed]
  devloop agentsview session list [--since 14d] [--limit N] [--project NAME]
  devloop agentsview session get ID
  devloop agentsview session messages ID [--around N] [--before N] [--after N]

Each look first has AgentsView read the sessions in, from the folders in conversation_folders of workplace.toml. It
prints the JSON of AgentsView unchanged, with --json and without. Everything else is refused before AgentsView is
started. Without an answer there is one sentence that says why, and exit status 1.
"""
import sys

from shared.agentsview.look import LookFailed, look_into_agentsview
from shared.settings import board_on, load
from shared.settings_check import require_valid


def main():
    cfg = load()
    require_valid(cfg, board_on(cfg))
    try:
        answer = look_into_agentsview(cfg, sys.argv[1:])
    except LookFailed as exc:
        sys.exit(f'FAILED {exc}')
    sys.stdout.buffer.write(answer)
