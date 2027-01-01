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
    """The seven agents, in the order in which they are started. By its role an agent is found in the settings, the
    records and the commands; what people call it is its agent_name()."""
    CONDUCTOR = 'conductor'
    DEVELOPER = 'developer'
    DEVELOPER_HARD = 'developer-hard'
    REVIEWER = 'reviewer'
    REVIEWER_HARD = 'reviewer-hard'
    FILTER = 'filter'
    FILTER_HARD = 'filter-hard'


ROLE_ORDER = tuple(TeamRole)


def agent_name(team_name, role):
    """The name that people see in Paca, on GitHub and in messages. `team_name` is `team.name` of the settings. The role
    may be another word than the seven, such as that of the Analyst."""
    return f'{team_name}-{role}'


# What an agent was called in an older kit: {the old name: the role}. Settings and records of that time have it, and
# nothing else in the code knows the old names.
OLD_NAMES = {**{role.name.lower(): role for role in TeamRole if role.name.lower() != role},
             **{agent_name('devloop', role): role for role in TeamRole}}
# And what its profile was called: {the old name: the new one}. Only the check and the change of old settings and
# `team install` use it.
OLD_PROFILES = {f'devloop_{role.name.lower()}': agent_name('devloop', role) for role in TeamRole}


class Provider(StrEnum):
    """The CLI that an agent runs in, by CAO's name for it. The kit writes profiles for these two."""
    CLAUDE_CODE = 'claude_code'
    CODEX = 'codex'


# A task runs in one lane. Each lane has its own developer, reviewer and filter.
def lane_role(job, lane):
    member = job if lane == Lane.NORMAL else f'{job}_{lane}'
    return TeamRole[member.upper()]
