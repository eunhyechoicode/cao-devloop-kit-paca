"""The statuses of the board in the kit's words. `paca.statuses` in the settings gives each one the name that the
project has for it in Paca."""
from enum import StrEnum


class BoardStatus(StrEnum):
    """Where a Story or a task stands on the board. The record of a task has its own steps: TaskStatus."""
    REFINEMENT = 'refinement'       # a draft, or a Story that a person stopped
    BACKLOG = 'backlog'
    TODO = 'todo'
    IN_PROGRESS = 'in_progress'
    REVIEW = 'review'
    DONE = 'done'
