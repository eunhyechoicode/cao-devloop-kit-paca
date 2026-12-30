"""The fixed words of a Story's record. The board's statuses in the kit's words are in shared/paca/statuses.py."""
from enum import StrEnum


class TaskStatus(StrEnum):
    """Where the work on a task stands. The board shows something else: TASK_TO_BOARD in task_status.py says what."""
    TODO = 'todo'
    IMPLEMENTING = 'implementing'
    REVIEW = 'review'
    FILTER = 'filter'               # the filter weighs the blockers that the review found
    FIXING = 'fixing'
    DONE = 'done'


class StoryState(StrEnum):
    """How far a Story has come. A stopped Story keeps its state: a stop is `blocked` in the record."""
    TASKS = 'tasks'                 # it has no pull request yet
    PULL_REQUEST = 'pr'             # GitHub's word is the longer one; the record keeps its 'pr'
    MERGED = 'merged'
    ABANDONED = 'abandoned'         # it ended without a merge; `ended` in the record says how


CLOSED = (StoryState.MERGED, StoryState.ABANDONED)


class StoryEnd(StrEnum):
    """How a Story ended without a merge."""
    GIVEN_UP = 'given_up'           # the team gave it up
    TAKEN_OVER = 'taken_over'       # a person took the conductor off it
    DELETED = 'deleted'             # Paca has it no more


class ReviewStage(StrEnum):
    """The two stages in which a commit of a task is reviewed, in their order."""
    REVIEW = 'review'
    FILTER = 'filter'               # it weighs the blockers of the first; only its verdict decides


class PullRequestStage(StrEnum):
    """The two stages in which the pull request is reviewed, in their order."""
    VERIFY = 'verify'               # the build and the tests
    FINAL = 'final'                 # the conductor's acceptance review


class Verdict(StrEnum):
    PASS = 'PASS'
    FAIL = 'FAIL'
    ENV_FAIL = 'ENV_FAIL'           # only for PullRequestStage.VERIFY: the build machine failed, not the code


class TaskOwner(StrEnum):
    """Who does a task."""
    AI = 'ai'                       # the team
    HUMAN = 'human'                 # a person; Paca has the same word for a kind of member


class TaskSource(StrEnum):
    """How a task came into the record."""
    AGENT = 'agent'                 # by `devloop story add-task`, if nothing else is said there
    MANUAL = 'manual'               # found on the board by `sync`, or given with `add-task --source manual`


class StopReason(StrEnum):
    """Why a Story is stopped. A stop, the kit's own word, makes the Story wait and leaves its state as it is.
    Once the record has no open task of a person, `devloop story resume` ends AFTER_MERGE; with the board on, so does
    `sync`. And `sync`, not `resume`, ends REFINEMENT once a person has set the status back."""
    HUMAN_DECISION = 'HUMAN_DECISION'
    HUMAN_APPROVAL = 'HUMAN_APPROVAL'       # the only one that does not hold the merge gate
    DEPENDENCY = 'DEPENDENCY'
    INFRASTRUCTURE = 'INFRASTRUCTURE'
    AGENT_FAILURE = 'AGENT_FAILURE'
    RETRY_LIMIT = 'RETRY_LIMIT'             # more fixes were needed than the settings allow
    AFTER_MERGE = 'AFTER_MERGE'             # it is merged, and a person still has tasks to do
    REFINEMENT = 'REFINEMENT'               # a person set the Story to Refinement on the board
