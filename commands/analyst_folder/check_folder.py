"""Checks what Claude Code would load in the Analyst's folder: which hooks besides the kit's own and which plugins,
whether the limits of the folder's project settings hold, and whether the search is set up there and nothing turns it
off. It only reads. Where the files stand, and which plugin is loaded, is from Claude Code's documentation: settings,
hooks, permissions, MCP, managed settings, and how plugins load."""
import json
import os
import shlex
import shutil
import sys
from enum import StrEnum
from fnmatch import fnmatchcase
from pathlib import Path

from commands.analyst_folder.clone_mark import clone_in, open_mark
from commands.analyst_folder.project_settings import (SEARCH_SERVER, SEARCH_TOOL_RULE, mcp_servers,
                                                      project_settings)

MANAGED_FOLDERS = (Path('/etc/claude-code'), Path('/Library/Application Support/ClaudeCode'))      # Linux, macOS
# With one of the first three the kit's hook does not run, with the last one no deny of the project settings counts.
SWITCHES = ('disableAllHooks', 'allowManagedHooksOnly', 'strictPluginOnlyCustomization',
            'allowManagedPermissionRulesOnly')
# The lists in which one entry turns the server of the search off, each with this entry.
SEARCH_TURNED_OFF_BY = {'disabledMcpjsonServers': SEARCH_SERVER, 'deniedMcpServers': {'serverName': SEARCH_SERVER},
                        'strictPluginOnlyCustomization': 'mcp'}


class WhereToLook(StrEnum):
    """The first word of a finding."""
    USER = 'USER'
    PROJECT = 'PROJECT'
    LOCAL = 'LOCAL'
    MANAGED = 'MANAGED'
    PLUGIN = 'PLUGIN'


def check_folder(folder):
    clone = clone_in(folder)
    mark = open_mark(clone)
    if not mark:
        sys.exit(f'REFUSED `devloop analyst_clone make` did not make {clone.parent}')
    mark.close()
    findings = findings_in(clone.parent, Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude'))
    for finding in findings:
        print(' '.join(finding.split()))
    print(f'FOUND {len(findings)}' if findings else
          "OK nothing found: no hook but the kit's own, no plugin, the limits hold, and the search is set up")
    sys.exit(1 if findings else 0)


def findings_in(folder, users_folder):
    findings = [f'{WhereToLook.LOCAL} {root}: a git repository with the folder in it, so Claude Code reads its local '
                'settings too' for root in folder.parents if (root / '.git').exists() and root != Path.home().resolve()]
    plugins = {plugin: (True, place) for plugin, place in plugins_without_an_entry(folder, users_folder).items()}
    for where, file in settings_files(folder, users_folder):
        settings = read_object(file)
        if settings is None:
            findings.append(f'{where} {file}: cannot be read as a JSON object, so nothing is known about it')
            continue
        kits = project_settings(folder) if where == WhereToLook.PROJECT else {}
        findings += [f'{where} {file}: {problem}' for problem in (
            *problems_in(settings, kits), *search_problems_in(settings, kits))]
        plugins |= {plugin: (enabled, file) for plugin, enabled in part(settings, 'enabledPlugins').items()}
    servers_file = folder / '.mcp.json'
    if not is_the_kits_server(read_object(servers_file), mcp_servers(folder)):
        findings.append(f'{WhereToLook.PROJECT} {servers_file}: there is not just the server that `make` writes')
    return findings + [f'{WhereToLook.PLUGIN} {shown_by}: {plugin} is enabled and may bring hooks'
                       for plugin, (enabled, shown_by) in plugins.items() if enabled]


def settings_files(folder, users_folder):
    """Where each stands. What a later one says of a plugin goes before what an earlier one says."""
    managed = [file for place in MANAGED_FOLDERS for file in (
        place / 'managed-settings.json', *sorted(place.glob('managed-settings.d/[!.]*.json')))]
    return [(WhereToLook.USER, users_folder / 'settings.json'),
            (WhereToLook.PROJECT, folder / '.claude' / 'settings.json'),
            (WhereToLook.LOCAL, folder / '.claude' / 'settings.local.json'),
            *((WhereToLook.MANAGED, file) for file in managed)]


def read_object(file):
    """The JSON object in this file: an empty one when there is no file, None when it cannot be read."""
    try:
        found = json.loads(file.read_bytes())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def part(settings, name):
    """The object with this name. What has another form is of no use to Claude Code either."""
    return settings[name] if isinstance(settings.get(name), dict) else {}


def entries(settings, name):
    """Those of the list with this name, and none when it has another form."""
    return settings[name] if isinstance(settings.get(name), list) else []


def problems_in(settings, kits):
    """`kits` is what `make` writes into this file. A problem names the event of a hook and never its command, which
    could hold a key."""
    hooks, kits_hooks = part(settings, 'hooks'), part(kits, 'hooks')
    denied = part(settings, 'permissions').get('deny') or []
    missing = [rule for rule in part(kits, 'permissions').get('deny', []) if rule not in denied]
    return [*(f'a hook for {event}' for event, groups in hooks.items() if groups and event not in kits_hooks),
            *(f'for {event} there is not just the hook that `make` writes' for event, groups in kits_hooks.items()
              if not is_the_kits_hook(hooks.get(event), groups)),
            *(f"{switch} turns the kit's hook or its limits off" for switch in SWITCHES
              if settings.get(switch) is True or 'hooks' in (settings.get(switch) or [])),
            *([f"does not deny {', '.join(missing)}"] if missing else [])]


def search_problems_in(settings, kits):
    """`kits` is what `make` writes into this file. Rules for other tools and servers are not looked at, but in the file
    that `make` writes nothing else is allowed."""
    permissions = part(settings, 'permissions')
    lists = (('enabledMcpjsonServers', settings, kits), ('allow', permissions, part(kits, 'permissions')))
    return [*(f'{name} does not have just what `make` writes' for name, found, written in lists
              if written and found.get(name) != written[name]),
            *(f'{name} turns the server of the search off' for name, entry in SEARCH_TURNED_OFF_BY.items()
              if entry in entries(settings, name)),
            *(f'{name} has a rule for the tool of the search' for name in ('deny', 'ask')
              if any(is_for_the_search(rule) for rule in entries(permissions, name)))]


def is_for_the_search(rule):
    """A rule names the tool, its server, or many tools with `*`; in brackets it may name some of the calls."""
    tool = str(rule).partition('(')[0]
    return tool == f'mcp__{SEARCH_SERVER}' or fnmatchcase(SEARCH_TOOL_RULE, tool)


def is_the_kits_server(found, kits):
    """Only the path of Python may differ, as in the hook."""
    try:
        python = found['mcpServers'][SEARCH_SERVER]['command']
    except (LookupError, TypeError):
        return False
    server = kits['mcpServers'][SEARCH_SERVER] | {'command': python}
    return isinstance(python, str) and is_python(python) and found == {'mcpServers': {SEARCH_SERVER: server}}


def is_python(program):
    """It has to be there still, as a file that can be run."""
    return shutil.which(program) is not None and Path(program).resolve().name.startswith('python')


def is_the_kits_hook(groups, kits_groups):
    """Only the path of Python may differ: `make` may have run with another one than this check."""
    try:
        python = shlex.split(groups[0]['hooks'][0]['command'])[0]
    except (LookupError, TypeError, ValueError):
        return False
    hook = kits_groups[0]['hooks'][0]
    command = hook['command'].replace(shlex.quote(sys.executable), shlex.quote(python), 1)
    return is_python(python) and groups == [{'hooks': [hook | {'command': command}]}]


def plugins_without_an_entry(folder, users_folder):
    """The plugins that Claude Code loads from these folders when no settings file names them, each with its folder.
    Only a manifest has the name for the id, and says whether the plugin starts enabled."""
    plugins = {}
    for place, pattern, origin in ((folder / '.claude', 'skills/*', 'skills-dir'),
                                   (users_folder, 'skills/*', 'skills-dir'),
                                   (users_folder, 'plugins/synced/**', 'synced')):
        for file in sorted(place.glob(f'{pattern}/.claude-plugin/plugin.json')):
            manifest, plugin_folder = read_object(file) or {}, file.parents[1]
            if manifest.get('defaultEnabled', True):
                plugins[f"{manifest.get('name', plugin_folder.name)}@{origin}"] = plugin_folder
    return plugins
