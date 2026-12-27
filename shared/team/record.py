"""The record of the team that runs, state/team.json: commands/team.py writes it. Library only."""
import json
import os


def team_file(cfg):
    return os.path.join(cfg['state_dir'], 'team.json')


def read_team(cfg):
    try:
        with open(team_file(cfg)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None
