"""The names that keep two teams on one machine apart, each as it follows from a team's name. shared/settings.py puts
them into the settings that are empty. The name of an agent is made in shared/team/roles.py. Library only."""
import os


def cao_session_name(team_name):
    """Without the cao- that CAO wants before it: commands/team.py adds that."""
    return team_name


def cao_group(team_name):
    return [team_name]


def pr_watch_name(team_name):
    return f'{team_name}-pr-watch'


def paca_receiver_name(team_name):
    return f'{team_name}-paca-receiver'


def clone_folder(clones_folder, team_name, role):
    """'' while there is no folder for the clones."""
    return os.path.join(clones_folder, team_name, role) if clones_folder else ''
