"""The agents of the team: the conductor, and a developer, a reviewer and a filter in each of the two lanes. The roles
of the board's members are in shared/paca/roles.py."""
from enum import StrEnum


class Lane(StrEnum):
    """Which developer, reviewer and filter a task gets. The conductor chooses it before the work starts."""
    NORMAL = 'normal'
    HARD = 'hard'


class Job(StrEnum):
    """What an agent of a lane does with a task."""
    DEVELOPER = 'developer'
    REVIEWER = 'reviewer'
    FILTER = 'filter'               # it weighs the blockers that the reviewer found


class TeamRole(StrEnum):
    """The seven agents, in the order in which they are started. In the hard lane a role is the job with `_hard`."""
    CONDUCTOR = 'conductor'
    DEVELOPER = 'developer'
    DEVELOPER_HARD = 'developer_hard'
    REVIEWER = 'reviewer'
    REVIEWER_HARD = 'reviewer_hard'
    FILTER = 'filter'
    FILTER_HARD = 'filter_hard'


class Provider(StrEnum):
    """The CLI that an agent runs in, by CAO's name for it. The kit writes profiles for these two."""
    CLAUDE_CODE = 'claude_code'
    CODEX = 'codex'


# A task runs in one lane. Each lane has its own developer, reviewer and filter; the hard lane's
# role carries the suffix.
def lane_role(job, lane):
    return job if lane == Lane.NORMAL else f'{job}_{lane}'
