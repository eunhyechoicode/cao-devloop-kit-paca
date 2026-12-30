"""The Story's own status on the board: which one is due by the record, how a Story moves from one to the next, and how
the board compares with the record. Without any I/O. Library only.

A stop has no status of its own: it is `blocked` in the record, and the Story keeps the status it had. Only a person
stops one by its status: they set it to Refinement (the reason REFINEMENT), and set the old status back to let it go on.
"""
from shared.paca.statuses import BoardStatus
from shared.story.record_questions import task_under_way
from shared.story.status import CLOSED, StopReason, TaskOwner, TaskStatus, Verdict

# How a Story moves: from its status on the board, compare_story tells whether it is only behind.
STORY_MOVES = {BoardStatus.BACKLOG: (BoardStatus.IN_PROGRESS,), BoardStatus.TODO: (BoardStatus.IN_PROGRESS,),
               BoardStatus.IN_PROGRESS: (BoardStatus.REVIEW,),
               BoardStatus.REVIEW: (BoardStatus.IN_PROGRESS, BoardStatus.DONE)}


def find_shortest_path(moves, start, end):
    """The statuses to pass through from start to end, end included; None when there is no way."""
    paths, seen = [[start]], {start}
    while paths:
        path = paths.pop(0)
        if path[-1] == end:
            return path[1:]
        for step in moves.get(path[-1], ()):
            if step not in seen:
                seen.add(step)
                paths.append(path + [step])
    return None


def status_key(cfg, name):
    """The kit's word for the name of a status, or None for a name it does not know."""
    return next((k for k, v in cfg['paca']['statuses'].items() if v == name), None)


def status_name(cfg, key):
    """The name on the board of a status in the kit's word."""
    return cfg['paca']['statuses'][key]


def stopped_on_board(data):
    """Does the record know that a person stopped the Story with the status Refinement? Any other stop that is open
    then is kept in this one, as `under`."""
    return (data.get('blocked') or {}).get('reason') == StopReason.REFINEMENT


def set_board_status(data):
    """The status the work has reached, worked out from the record after every command. The Story is in
    Review when no task is under way and the last thing that counts is a verify, or a result that is
    no FAIL; what counts besides is an AI task that was done, because it brings new commits. Otherwise
    it is In Progress. A stopped Story keeps the status it has and remembers where it goes on. After
    the merge only `reported` moves it, and a closed one stays where it is."""
    if data.get('merged') or data['state'] in CLOSED:
        return
    last = next((e for e in reversed(data['history']) if e['event'] in ('verify', 'pr-result')
                 or e['event'] == 'task' and e['status'] == TaskStatus.DONE and e['owner'] == TaskOwner.AI),
                {'event': 'open'})
    checked = last['event'] in ('verify', 'pr-result') and last.get('verdict') != Verdict.FAIL
    board_status = BoardStatus.REVIEW if checked and not task_under_way(data) else BoardStatus.IN_PROGRESS
    if data.get('blocked'):
        data['blocked']['resume'] = board_status
    else:
        data['board_status'] = board_status


def compare_story(cfg, data, shown):
    """The Story's status on the board against the record: (problem line or None, statuses to go through)."""
    due, seen, names = data.get('board_status'), status_key(cfg, shown), cfg['paca']['statuses']
    if not due or seen == due or seen == BoardStatus.REFINEMENT and stopped_on_board(data):
        return None, []
    says = f"{data['story']} is {shown or 'without a status'} on the board, the record says {names[due]}"
    path = find_shortest_path(STORY_MOVES, seen, due)
    return (f'STATUS_BEHIND {says}', path) if path else (f'STATUS_CONFLICT {says}', [])
