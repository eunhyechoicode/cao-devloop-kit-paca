"""The settings with which a Story starts, for its record: the kit's commit, the model and the effort of each role of
the team that runs, and the agent tools that are enabled. Library only."""
import os
import subprocess

from shared.connections import KIT_COMMIT_TIMEOUT_SECONDS
from shared.kit_folder import KIT_FOLDER
from shared.settings import TOOL_ROLES, agent_tools_on
from shared.story.records import not_recorded
from shared.team.record import read_team
from shared.team.roles import ROLE_ORDER


def settings_at_open(cfg):
    return {'kit_commit': read_kit_commit(), 'team': models_and_efforts(cfg), 'agent_tools': enabled_agent_tools(cfg)}


def read_kit_commit():
    environment = {name: value for name, value in os.environ.items() if not name.startswith('GIT_')}
    try:        # with --git-dir git does not look for a repository in the folders above the kit
        git = subprocess.run(['git', f'--git-dir={KIT_FOLDER}/.git', 'rev-parse', '--verify', 'HEAD'], env=environment,
                             capture_output=True, text=True, timeout=KIT_COMMIT_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return not_recorded('git took too long')
    except OSError:
        return not_recorded('git could not be started')
    if git.returncode:      # what git says about it can have a path
        return not_recorded(f"git found no commit in the kit's folder: exit status {git.returncode}")
    return git.stdout.strip()


def models_and_efforts(cfg):
    team = read_team(cfg)
    if not team:
        return not_recorded('there is no readable record of the team')
    return {role: model_and_effort(team['roles'].get(role)) for role in ROLE_ORDER}


def model_and_effort(agent):
    if not agent:
        return not_recorded('the record of the team does not have this role')
    if not agent.get('model') or 'effort' not in agent:
        return not_recorded('the record of the team does not have its model and effort')
    return {'model': agent['model'], 'effort': agent['effort'] or 'model default'}


def enabled_agent_tools(cfg):
    return [tool for tool in TOOL_ROLES if agent_tools_on(cfg) and cfg['agent_tools'][tool]['enabled']]
