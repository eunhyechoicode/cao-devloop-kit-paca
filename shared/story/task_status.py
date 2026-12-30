"""What the status of a task means: its status on the board, and which role has the task. Without any I/O. Library only.

Internal steps and the statuses of the board are kept apart on purpose. A task is `implementing`,
`review`, `filter`, `fixing` or `done` here; the board only ever shows Todo, In Progress, Review and
Done.

A task runs in one lane, normal or hard, which the conductor chooses before the work starts. Each
lane has its own developer, reviewer and filter. On one commit the reviewer reviews, then the filter
keeps each blocker it can confirm and drops the others with a reason; only the filter's verdict
decides between a fix and done.
"""
from shared.paca.statuses import BoardStatus
from shared.story.status import ReviewStage, TaskStatus
from shared.team.roles import Job, Lane, lane_role

TASK_TO_BOARD = {TaskStatus.TODO: BoardStatus.TODO, TaskStatus.IMPLEMENTING: BoardStatus.IN_PROGRESS,
                 TaskStatus.FIXING: BoardStatus.IN_PROGRESS, TaskStatus.REVIEW: BoardStatus.REVIEW,
                 TaskStatus.FILTER: BoardStatus.REVIEW, TaskStatus.DONE: BoardStatus.DONE}
# The job that has the task at each status; the lane says which of the two agents does it.
STATUS_JOB = {TaskStatus.TODO: Job.DEVELOPER, TaskStatus.IMPLEMENTING: Job.DEVELOPER,
              TaskStatus.FIXING: Job.DEVELOPER, TaskStatus.REVIEW: Job.REVIEWER, TaskStatus.FILTER: Job.FILTER}


class UnknownStatus(ValueError):
    """The record gives a task a status that is none; the message names it and the allowed ones."""


def status_of(task):
    """The task's status as the record has it, for a look into TASK_TO_BOARD or STATUS_JOB."""
    if task['status'] not in TaskStatus:
        raise UnknownStatus(f"{task['key']} has the status {task['status']!r}; allowed: {', '.join(TaskStatus)}")
    return task['status']


def acting(cfg, task, job):
    """The role that does `job` (developer, reviewer or filter) for the task now. A normal-lane task that needed
    limits.hard_lane_after_fixes fixes has its later reviews and filters done by the hard lane. The fixes stay with the
    developer who wrote the task."""
    lane = task.get('lane') or Lane.NORMAL
    if job != Job.DEVELOPER and task.get('rounds', 0) >= cfg['limits']['hard_lane_after_fixes']:
        lane = Lane.HARD
    return lane_role(job, lane)


def verdicts(task):
    """`review=FAIL filter=PASS `: what was said about the task's present commit."""
    seen = task.get('reviews') or {}
    return ''.join(f"{stage}={seen[stage]['verdict']} " for stage in ReviewStage
                   if seen.get(stage) and seen[stage].get('head') == task.get('head'))
