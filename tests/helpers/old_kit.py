"""Stands in for what a kit from before the agents' one name has left: its texts, with the names of that time."""
import re

from shared.team.roles import OLD_NAMES


def with_old_names(text):
    old = {str(role): name for name, role in OLD_NAMES.items()}
    return re.sub('|'.join(sorted(old, reverse=True)), lambda found: old[found[0]], text)       # the longer one first
