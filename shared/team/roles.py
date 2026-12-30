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
    """The seven agents, in the order in which they are started. Each has the name that its account in Paca
    shows, and no other place in the code has these names."""
    CONDUCTOR = 'devloop-conductor'
    DEVELOPER = 'devloop-developer'
    DEVELOPER_HARD = 'devloop-developer-hard'
    REVIEWER = 'devloop-reviewer'
    REVIEWER_HARD = 'devloop-reviewer-hard'
    FILTER = 'devloop-filter'
    FILTER_HARD = 'devloop-filter-hard'


ROLE_ORDER = tuple(TeamRole)

# What an agent was called in an older kit: {the old name: the role}. Settings, records and profiles of that time have
# it, and nothing else in the code knows the old names.
OLD_NAMES = {role.name.lower(): role for role in TeamRole}
# And what its profile was called: {the old name: the new one}. Only the check and the change of old settings and
# `team install` use it.
OLD_PROFILES = {f'devloop_{old}': str(role) for old, role in OLD_NAMES.items()}


class Provider(StrEnum):
    """The CLI that an agent runs in, by CAO's name for it. The kit writes profiles for these two."""
    CLAUDE_CODE = 'claude_code'
    CODEX = 'codex'


# A task runs in one lane. Each lane has its own developer, reviewer and filter.
def lane_role(job, lane):
    member = job if lane == Lane.NORMAL else f'{job}_{lane}'
    return TeamRole[member.upper()]
