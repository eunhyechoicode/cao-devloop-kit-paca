"""Stands in for what an older kit has left: its texts, with the names that the agents had then."""
import json
import re

from shared.team.roles import OLD_NAMES, TeamRole, agent_name

# {role: what it was called}, of the last kit before the roles had a name of their own, and of an older one. In that one
# the profiles had other names too.
WITH_DEVLOOP = {role: old for old, role in OLD_NAMES.items() if old.startswith('devloop-')}
WITH_UNDERSCORE = {role: old for old, role in OLD_NAMES.items() if '_' in old}


def with_old_names(text, names):
    """For settings and state/team.json. In the settings each agent's table gets the `profile` that it had."""
    roles = '|'.join(sorted(TeamRole, reverse=True))       # the longer one first

    def with_profile(head):
        name = agent_name('devloop', head[1])
        return f'{head[0]}\nprofile = "{name.replace('-', '_') if names == WITH_UNDERSCORE else name}"'
    text = re.sub(rf'^\[team\.({roles})\].*', with_profile, text, flags=re.M)
    return re.sub(rf'''(^|["'.])({roles})(?=["'.\]}}]| =)''',
                  lambda found: found[1] + names.get(found[2], found[2]), text, flags=re.M)


def record_with_old_names(text, names):
    """For the record of a Story, which has words such as filter for other things too."""
    def rename(table):
        return {key: names.get(value, value) if key in ('role', 'by') else
                {names.get(role, role): item for role, item in value.items()} if key == 'team' else value
                for key, value in table.items()}
    return json.dumps(json.loads(text, object_hook=rename))
