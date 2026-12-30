"""May a Story start: its type, its status, its assignees and its blockers as Paca has them, without any I/O. A Story is
taken from Backlog or Todo; nothing here moves one out of Refinement. Library only.
"""
from shared.paca.api import MemberType
from shared.paca.statuses import BoardStatus
from shared.team.roles import TeamRole

STARTS = (BoardStatus.BACKLOG, BoardStatus.TODO)      # where a Story may start


def unfinished(cfg, blockers):
    """The blockers that are not Done. One that the key may not read has no status, so it is one of them."""
    return [b for b in blockers if b['status'] != cfg['paca']['statuses'][BoardStatus.DONE]]


def not_admitted(cfg, story, members, blockers):
    """Why a Story, as Paca has it, may not start, or None."""
    conf = cfg['paca']
    names = {m['id']: m['name'] for m in members}
    team = [m['id'] for m in members if m['kind'] != MemberType.HUMAN]
    # Someone who left the project is still an assignee, and nothing says any more what they were.
    people = [names.get(a, f'{a} (no member any more)') for a in story['assignees'] if a not in team]
    start, done = [conf['statuses'][k] for k in STARTS], conf['statuses'][BoardStatus.DONE]
    waits_for = [b['key'] or f"{b['id']} (the key may not read it)" for b in unfinished(cfg, blockers)]
    if story['type'] != conf['types']['story']:
        return f"type={story['type'] or 'none'}, only a {conf['types']['story']} starts a run"
    if story['status'] not in start:
        return f"status={story['status'] or 'none'}, not {' or '.join(start)}"
    if people:
        return f"it is assigned to a person: {', '.join(people)}"
    if conf['members'][TeamRole.CONDUCTOR] not in story['assignees']:
        return 'it is not assigned to the conductor'
    if waits_for:
        return f"it is blocked by {', '.join(waits_for)}, not {done} yet"
    return None
