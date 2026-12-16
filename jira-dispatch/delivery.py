#!/usr/bin/env python3
"""Hand a claimed Story to the conductor that already runs: one message in its CAO inbox.
Library only. Nothing here starts, restarts or creates an agent.

The first line is the machine-readable one; the claim id on the second line lets a lost answer
be settled by looking, instead of by sending the Story twice.
"""
from alerts import read_team

SENDER = 'devloop-dispatch'


def message(project, claim):
    return (f"DEVLOOP DISPATCH story={claim['story']} project={project} "
            f"delegation_id={claim['delegation_id'] or '-'}\n"
            f"claim={claim['claim']}\n"
            'Take it per playbooks/conductor.md "Start a Story": read it in Jira yourself, then run '
            'story.py open. This message is from jira-dispatch, not an agent: do not reply to it.')


def conductor_id(cfg, cao):
    """The running conductor's terminal, or None when the team is not up."""
    team = read_team(cfg) or {}
    tid = ((team.get('roles') or {}).get('conductor') or {}).get('id')
    if not tid or tid not in {t['id'] for t in cao.session_terminals(team['session'])}:
        return None
    return tid


def arrived(cao, terminal_id, claim):
    """Is this claim's message already in the conductor's inbox?"""
    mark = f"claim={claim['claim']}"
    return any(mark in (m.get('message') or '').splitlines()
               for m in cao.inbox(terminal_id, limit=50, sender_id=SENDER))


def send(cao, terminal_id, project, claim):
    """True only when CAO confirms it stored the message."""
    ok, _ = cao.deliver(terminal_id, SENDER, message(project, claim))
    return ok
