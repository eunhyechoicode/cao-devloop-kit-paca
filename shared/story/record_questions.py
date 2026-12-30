"""The short questions to the record of a Story that several files ask. Without any I/O. Library only.

The record keeps `state` (tasks, pr, merged, abandoned), which devloop-pr-watch relies on,
and next to it `board_status`, `blocked`, how it `ended` without a merge, and the head commits each
result belongs to.
"""
from shared.story.status import TaskOwner, TaskStatus


def is_human(task):
    return task.get('owner') == TaskOwner.HUMAN


def open_before_merge(data):
    return [t for t in data.get('tasks', []) if not t.get('after_merge') and t.get('status') != TaskStatus.DONE]


def open_human(data):
    return [t for t in data.get('tasks', []) if is_human(t) and t.get('status') != TaskStatus.DONE]


def task_under_way(data):
    """The task that is being worked on, or None. Only an AI task is ever between todo and done."""
    return next((t for t in data['tasks'] if t['status'] not in (TaskStatus.TODO, TaskStatus.DONE)), None)


def work_snapshot(data):
    """What the task records on the pull request have to cover: every task and its last commit."""
    return {t['key']: t.get('head') or '' for t in data.get('tasks', [])}


def taken_by_person(data):
    """{key: on_board()} of the subtasks that a sync found taken by a person, for the stop that is open. What was seen
    first stays until the stop ends, because a person's word is about that. {} without a stop."""
    return (data.get('links') or {}).get('taken', {}) if data.get('blocked') else {}


def last_result(data, stage, head):
    """The newest verify or final verdict on this head, or None."""
    for res in reversed(data.get('pr_results', [])):
        if res.get('stage') == stage and res.get('head') == head:
            return res.get('verdict')
    return None


def armed_on_head(data):
    return bool(data.get('armed')) and data['armed'].get('head') == data.get('pr_head')
