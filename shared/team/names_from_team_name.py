"""The names that keep two teams on one machine apart, each as it follows from a team's name. shared/settings.py puts
them into the settings that are empty, except that of the project in Paca, which is no setting. The name of an agent is
made in shared/team/roles.py. Library only."""
import os


def cao_session_name(team_name):
    """Without the cao- that CAO wants before it: session_name() adds that."""
    return team_name


def session_name(cfg):
    """The session as CAO has it, from the setting `cao.session`."""
    name = cfg['cao']['session']
    return name if name.startswith('cao-') else f'cao-{name}'


def cao_group(team_name):
    return [team_name]


def pr_watch_name(team_name):
    return f'{team_name}-pr-watch'


def paca_receiver_name(team_name):
    return f'{team_name}-paca-receiver'


def paca_project_name(team_name):
    """What a person calls the team's project in Paca, such as Old Team. The kit does not look for it there."""
    return f'{team_name.capitalize()} Team'


def clone_folder(clones_folder, team_name, role):
    """'' while there is no folder for the clones."""
    return os.path.join(clones_folder, team_name, role) if clones_folder else ''
