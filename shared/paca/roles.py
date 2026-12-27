"""The roles of the board's members: checks that the members in paca.members of the settings are service accounts of the
project. The agents of the team are in shared/team/roles.py. Library only."""
from shared.paca.api import PacaError


def wrong_roles(roles, members):
    """A line for each role in `roles` (paca.members of the settings) whose member is no service account
    among the project's `members`."""
    kinds = {m['id']: m['kind'] for m in members}
    return [f'paca.members.{role} has to be a service account of the project; it is '
            + (f'of the kind {kinds[member]}' if member in kinds else 'no member of it')
            for role, member in roles.items() if kinds.get(member) != 'service_account']


def check_roles(roles, members):
    """Raises an error with the first of wrong_roles()."""
    for line in wrong_roles(roles, members):
        raise PacaError(0, line)
