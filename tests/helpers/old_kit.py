"""Stands in for what a kit from before the agents' one name has left: its texts, with the names of that time."""
import re

from shared.team.roles import OLD_NAMES


def with_old_names(text):
    old = {str(role): name for name, role in OLD_NAMES.items()}
    return re.sub(f"""(profile"? *[=:] *["'])?({'|'.join(sorted(old, reverse=True))})""",       # the longer one first
                  lambda found: (f'{found[1]}devloop_' if found[1] else '') + old[found[2]], text)
