"""The record of the team that runs, state/team.json: commands/team.py writes it. Library only."""
import json
import os

from shared.team.roles import agent_name


def team_file(cfg):
    return os.path.join(cfg['state_dir'], 'team.json')


def read_team(cfg):
    try:
        with open(team_file(cfg)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


OTHER_PROFILES = ('the team runs with other profiles than the settings name: close its session in CAO, then run '
                  'bin/devloop team install and bin/devloop team up')


def other_profiles(cfg):
    """{terminal: profile} of each agent in the record that was started with another profile than the settings name now,
    as before a change of `team.name` or an update of the kit that gave the profiles new names."""
    agents = (read_team(cfg) or {}).get('roles') or {}
    return {agent['id']: agent['profile'] for role, agent in agents.items()
            if agent['profile'] != agent_name(cfg['team']['name'], role)}


OLD_ROLES = ("the team's profiles are from before the roles changed: close its session in CAO, then run "
             'bin/devloop team install and bin/devloop team up')


def terminals_with_new_roles(cfg):
    """Those whose agents `devloop team up` started while each installed profile had the role of today. CAO knows only
    the name of a profile, which can be the same before and after."""
    return (read_team(cfg) or {}).get('terminals_with_new_roles', [])


def has_agent_with_old_role(cfg):
    """Is an agent in the record of which nothing says that it was started with the role of today?"""
    record = read_team(cfg) or {}       # once: `up` can write it between two readings
    with_new_roles = record.get('terminals_with_new_roles', [])
    return any(agent['id'] not in with_new_roles for agent in (record.get('roles') or {}).values())
