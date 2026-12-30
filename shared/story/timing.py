"""Where the time of a Story went: the minutes of each step of its tasks, from the history in the record. Without any
I/O. Library only.
"""
from datetime import datetime

from shared.story.record_questions import is_human
from shared.story.status import TaskStatus, Verdict

STEPS = (TaskStatus.IMPLEMENTING, TaskStatus.REVIEW, TaskStatus.FILTER, TaskStatus.FIXING)


def timing(data):
    """(minutes from the first to the last entry, [{key, summary, <step>: minutes, failed}]).

    A step lasts from its `task` entry to the task's next one, so the conductor's own minutes and a
    stop in the middle count for the step they interrupted."""
    history = data.get('history') or []
    at = [datetime.strptime(e['at'], '%Y-%m-%dT%H:%M:%SZ') for e in history]
    rows = []
    for task in data.get('tasks', []):
        if is_human(task):
            continue
        row = {'key': task['key'], 'summary': task['summary'], **dict.fromkeys(STEPS, 0.0),
               'failed': [e['stage'] for e in history if e['event'] == 'review' and e.get('task') == task['key']
                          and e['verdict'] == Verdict.FAIL]}
        moves = [(when, e['status']) for when, e in zip(at, history)
                 if e['event'] == 'task' and e.get('task') == task['key']]
        for (start, status), (end, _) in zip(moves, moves[1:]):
            if status in row:
                row[status] += (end - start).total_seconds() / 60
        rows.append(row)
    return ((at[-1] - at[0]).total_seconds() / 60 if at else 0.0), rows
