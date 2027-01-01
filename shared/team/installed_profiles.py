"""Whether an installed profile names a file of the kit that is gone, as one does that was installed before an update of
the kit moved the file: an agent that starts with it finds no playbook or no tools. And whether a profile is one of
this kit. Read only. Library only."""
import os
import re
from pathlib import Path

from shared.team.roles import ROLE_ORDER, agent_name

END = r'''\s`"',;:|()\]>}#'''       # what ends a path in Markdown and in the lines of an MCP server
# What the kit writes while it runs, and what is no file: a placeholder, a glob, a folder.
NOT_CHECKED = re.compile(r'state(/|$)|.*([<{\[$*?]|/$)')


def installed_profile(name):
    """Where `cao install` puts a profile and CAO reads it. Its home is found as CAO finds it."""
    home = os.environ.get('CAO_HOME_DIR', '').strip() or '~/.aws/cli-agent-orchestrator'
    return os.path.join(os.path.expanduser(home), 'agent-store', f'{name}.md')


def is_installed_for(name, kit):
    """Is there an installed profile of this name whose text names the folder of this kit, over a link or not?"""
    try:
        with open(installed_profile(name), encoding='utf-8') as fh:
            text = fh.read()
    except FileNotFoundError:
        return False
    return any(os.path.realpath(path) == os.path.realpath(kit) for path in re.findall('`(/[^`]+)`', text))


def profiles_not_used(cfg):
    """The names of the installed profiles of this kit that none of the seven agents has now."""
    used = [agent_name(cfg['team']['name'], role) for role in ROLE_ORDER]
    installed = sorted(file.stem for file in Path(installed_profile('x')).parent.glob('*.md'))
    return [name for name in installed if name not in used and is_installed_for(name, cfg['kit'])]


def files_named(text, kit):
    """The files of the kit that a text names as KIT/<file> or with the kit's whole folder, relative to that folder."""
    # A folder that stands alone is matched too, with no path: so nothing inside its name is read as a path.
    paths = re.findall(rf'(?<![\w/.-])(?:KIT|{re.escape(kit)})(?:/([^{END}]+?)(?=[.!?]*(?:\*\*|[{END}]|$)))?', text)
    return [path for path in paths if path and not NOT_CHECKED.match(path)]


def file_that_is_gone(cfg, roles):
    """'' when each file that the installed profiles of these roles name is there, else one line about the first that is
    not. The text of a profile has the command and the arguments of its MCP servers too."""
    for role in roles:
        name = agent_name(cfg['team']['name'], role)
        try:
            with open(installed_profile(name), encoding='utf-8') as fh:
                text = fh.read()
        except FileNotFoundError:
            continue        # it is not installed, which CAO says when the agent is to start
        for path in files_named(text, cfg['kit']):
            if not os.path.exists(os.path.join(cfg['kit'], path)):
                return (f'the installed profile of {name} names {path}, which is not in the kit: '
                        'run bin/devloop team install')
    return ''
