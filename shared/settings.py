"""The settings of this install: which there are, and how they are read, workplace.toml deep-merged with
workplace.local.toml. read_settings() is the one function that puts the two files together. A command calls it through
load(), which ends the command when it cannot; a program that runs all the time, through shared/reread_settings.py.
shared/settings_check.py checks them. Library only.

Values are never secrets: the CAO token and the GitHub App key are referenced by env-var name
or file path only.
"""
import copy
import json
import os
import re
import sys
import tomllib
from collections import namedtuple
from enum import StrEnum

from shared.kit_folder import KIT_FOLDER
from shared.paca.statuses import BoardStatus
from shared.paca.story_numbers import StoryNumber
from shared.team.names_from_team_name import (cao_group, cao_session_name, clone_folder, paca_receiver_name,
                                              pr_watch_name)
from shared.team.roles import OLD_NAMES, Provider, TeamRole


class GateMode(StrEnum):
    """What the merge gate does when every condition holds."""
    ACT = 'act'
    OBSERVE = 'observe'     # it only says when it would switch auto-merge on


# The roles that work in a clone of the repository and read its AGENTS.md.
CLONE_ROLES = tuple(role for role in TeamRole if role != TeamRole.CONDUCTOR)
# tool -> the roles that may have it (commands/agent_tools.py). semble and ChunkHound are for every
# role: the conductor searches in the clone that it reads. AgentsView shows how a teammate worked, which a reviewer
# must not know and a repository must not tell.
TOOL_ROLES = {'semble': tuple(TeamRole), 'chunkhound': tuple(TeamRole), 'agentsview': (TeamRole.CONDUCTOR,)}
PACA_VERSION = 'v0.24.0'   # the one release that shared/paca/api.py is written for
PACA_NAMES = {
    'statuses': tuple(BoardStatus),
    'types': ('story', 'task', 'bug'),
    'members': tuple(TeamRole),
}
AGENTS_WITH_ACCOUNT = PACA_NAMES['members'] + ('analyst',)   # in paca.accounts; the Analyst's may stay empty

# What a row of SETTINGS, below, can say:
#   Text(form, words)   a text of this form, a regular expression, which the words describe; with `int` also a number
#   a range             a whole number in it; one that ends with sys.maxsize has no highest value
#   Number(lowest)      a number from there on, whole or not
#   an enum, a tuple    one of its values
#   [row]               a list, each of it as the row says
#   {key: row}          a table
Text = namedtuple('Text', 'form words also', defaults=(str,))
Number = namedtuple('Number', 'lowest')
SWITCH = (True, False)
FROM_0, FROM_1 = range(sys.maxsize), range(1, sys.maxsize)
# Of a model, each for a million of these model tokens. The table of a Story names one that is missing.
PRICES = ('input', 'cache_write_5m', 'cache_write_1h', 'cache_read', 'output')
ANY_TEXT = Text(r'(?s:.*)', 'a text')
NAME = Text(r'.*\S.*', 'a text that is not empty')
TEAM_NAME = Text(r'[a-z][a-z0-9]{1,11}', '2 to 12 small letters and digits, and begin with a letter')
# Empty only while `team.name` is wrong, from which it follows then: the check reports that one alone.
PROGRAM = Text(r'([A-Za-z0-9_][A-Za-z0-9_-]{0,58})?',
               'a name of at most 59 letters, digits, _ and -, and not begin with -, or empty')
PATH = Text(r'.*', 'the path of a file')
ABSOLUTE_PATH = Text(r'/.+', 'an absolute path')
ABSOLUTE_PATH_OR_EMPTY = Text(r'(/.+)?', 'an absolute path, or empty')
PORT = r'0*(6553[0-5]|655[0-2][0-9]|65[0-4][0-9]{2}|6[0-4][0-9]{3}|[1-5][0-9]{4}|[0-9]{1,4})'
ORIGIN = rf'https?://(\[[^\s/?#@]+\]|[^\s/?#@:]+)(:{PORT})?'      # the scheme, the host and the port
ADDRESS = ORIGIN + r'(/[^\s?#@]*)?'
ADDRESS_WORDS = 'an http(s) address with a host, without a login, query or fragment; a port is a number up to 65535'
UUID = r'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}'
OCTET = r'(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])'

# A row for each setting, in the order of workplace.toml: what it may be. A new one gets a line here and one there.
SETTINGS = {
    'repo': Text(r'[^\s/]+/[^\s/]+', 'owner/name'),
    'owner_login': NAME,
    'base_branch': NAME,
    'mode': GateMode,
    'paused': SWITCH,
    'model_prices': [{'model': NAME, **dict.fromkeys(PRICES, Number(0))}],
    'full_test_commands': [NAME._replace(form=r'(?s:.*\S.*)')],
    'clones_folder': ABSOLUTE_PATH_OR_EMPTY,
    'cao': {
        'api': Text(rf'(?i:{ORIGIN}(/[^\s?#]*)?)?', ADDRESS_WORDS),       # also HTTP://, and an @ in the path
        'token_env': ANY_TEXT,
        'token_env_file': PATH,
        'session': ANY_TEXT,
        'group': [NAME],
    },
    'github_app': {
        'app_id': Text(r'.*', "the App's id, as a text or a number", int),
        'private_key_path': PATH,
        'bot_login': ANY_TEXT,
    },
    'paca': {
        'enabled': SWITCH,
        'url': Text(ADDRESS, ADDRESS_WORDS),
        'web_url': Text(f'({ADDRESS})?', ADDRESS_WORDS),
        'project_id': Text(UUID, "the project's id (a UUID in small letters)"),
        'key_file': ABSOLUTE_PATH,
        'task_prefix': Text(r'[A-Z0-9]{1,10}', 'one to ten capital letters and digits'),
        'time_logging': SWITCH,
        'mcp': {
            'runner': Text(r'\S.*', 'the program that runs a package, such as npx'),
            'package': Text(r'(@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*', "the package's name without a version"),
            'version': Text(r'[0-9]+\.[0-9]+\.[0-9]+',
                            f'one exact version, such as {PACA_VERSION[1:]}, no range and no tag'),
        },
        'statuses': dict.fromkeys(PACA_NAMES['statuses'], Text(r'.*\S.*', 'a name')),
        'types': dict.fromkeys(PACA_NAMES['types'], Text(r'.*\S.*', 'a name')),
        'members': dict.fromkeys(PACA_NAMES['members'], Text(UUID, "a member's id (a UUID in small letters)")),
        'accounts': dict.fromkeys(AGENTS_WITH_ACCOUNT, Text(f'({UUID})?', "an account's id (a UUID in small letters)")),
        'custom_fields': dict.fromkeys(StoryNumber, Text(r'[a-z0-9_]*', "a custom field's key (small letters, digits "
                                                                        'and _), or empty')),
    },
    'paca_receiver': {
        'name': PROGRAM,
        'address': Text(rf'{OCTET}(\.{OCTET}){{3}}', 'an IPv4 address'),
        'listen_on_every_interface': SWITCH,
        'port': range(1, 65536),
        'path': Text(r'/(?!/)[A-Za-z0-9._~/-]*', 'a path such as /paca, with one slash first and no query'),
        'cert_file': ABSOLUTE_PATH,
        'key_file': ABSOLUTE_PATH,
        'secret_file': ABSOLUTE_PATH,
        'start_secret_file': ABSOLUTE_PATH_OR_EMPTY,
        'max_body_bytes': FROM_1,
        'max_age_seconds': FROM_1,
        'read_interval_seconds': FROM_1,
        'read_error_limit': FROM_1,
        'open_within_seconds': FROM_1,
    },
    'merge_policy': {
        'default': ('auto',),
        'manual_approval_label': ANY_TEXT,
        'require_current_head': (True,),
        'approvers': [NAME],
    },
    'clones': dict.fromkeys(TeamRole, ABSOLUTE_PATH_OR_EMPTY),
    'checks': {
        'ci': ANY_TEXT,
        'codex': NAME,
        'final': NAME,
        'policy': ANY_TEXT,
        'task_review': NAME,
        'task_filter': NAME,
    },
    'doc_tasks': {
        'enabled': SWITCH,
        'dir': ANY_TEXT,
        'board_links': SWITCH,
    },
    'agent_tools': {
        'enabled': SWITCH,
        **{tool: {'enabled': SWITCH, 'roles': [roles]} for tool, roles in TOOL_ROLES.items()},
    },
    'limits': {
        'task_review_rounds': FROM_0,
        'hard_lane_after_fixes': FROM_1,
        'pr_fix_rounds': FROM_0,
        'final_review_rounds': FROM_0,
        'max_changed_lines': FROM_1,
    },
    'team': {'name': TEAM_NAME, **dict.fromkeys(TeamRole, {
        'provider': Provider,
        'model': NAME,
        'label': NAME,
        'effort': Text(r'[a-z]*', "a level such as low, medium, high or xhigh, or empty: the model's default"),
        'workdir': ANY_TEXT,
    })},
    'conversation_folders': dict.fromkeys(Provider, ABSOLUTE_PATH),
    'watch': {
        'name': PROGRAM,
        'interval_seconds': FROM_1,
        'idle_no_report_seconds': FROM_0,
        'processing_stall_seconds': FROM_0,
        'renotify_seconds': FROM_0,
        'remind_seconds': FROM_1,
        'idle_team_seconds': FROM_1,
        'no_progress_seconds': FROM_1,
        'poll_error_limit': FROM_1,
        'notify_webhook_file': ABSOLUTE_PATH_OR_EMPTY,
        'notify_webhook_env': ANY_TEXT,
        'notify_command': ANY_TEXT,
    },
}
MAY_BE_MISSING = ('effort',)                # of a role
ADDED = ('kit', 'state_dir', 'work_dir')    # by load(); no settings
BOARD_TABLES = ('paca', 'paca_receiver')    # only the board needs them; what is empty there is not filled in yet


def deep_merge(base, extra):
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def dotted(cfg, key, default=None):
    node = cfg
    for part in key.split('.'):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def _expand(value, cfg):
    """Expand {kit} and {a.b} references inside string values."""
    if not isinstance(value, str):
        return value

    def repl(match):
        name = match.group(1)
        if name == 'kit':
            return cfg['kit']
        found = dotted(cfg, name)
        return str(found) if found is not None else match.group(0)

    return os.path.expanduser(re.sub(r'\{([a-z_][a-z0-9_.-]*)\}', repl, value))


def _prepared(table, rows=SETTINGS):
    """`table` with ~ expanded in its paths, and without the keys that only explain: they start with an underscore. A
    wrong value stays as it is, for the check to report."""
    out = {}
    for key, value in table.items():
        row = rows.get(key)
        if isinstance(value, dict):
            value = _prepared(value, row if isinstance(row, dict) else {})
        elif isinstance(value, str) and row in (PATH, ABSOLUTE_PATH, ABSOLUTE_PATH_OR_EMPTY):
            value = os.path.expanduser(value)
        if not key.startswith('_'):
            out[key] = value
    return out


def settings_from_team_name(team_name, clones_folder):
    """{the name of a setting: what it is for the team of this name while the files leave it empty}."""
    return {'cao.session': cao_session_name(team_name), 'cao.group': cao_group(team_name),
            'paca_receiver.name': paca_receiver_name(team_name), 'watch.name': pr_watch_name(team_name),
            **{f'clones.{role}': clone_folder(clones_folder, team_name, role) for role in TeamRole}}


def with_names_from_team_name(settings):
    """These settings with what follows from `team.name` in each one that is empty. A wrong `team.name` gives nothing,
    and a wrong `clones_folder` no clone: the check reports them."""
    team_name, clones_folder = dotted(settings, 'team.name'), settings.get('clones_folder')
    if not isinstance(team_name, str) or not re.fullmatch(TEAM_NAME.form, team_name):
        return settings
    if not isinstance(clones_folder, str) or not re.fullmatch(ABSOLUTE_PATH.form, clones_folder):
        clones_folder = ''
    filled = {}
    for name, value in settings_from_team_name(team_name, clones_folder).items():
        if dotted(settings, name) == type(value)():     # '' or []; a value of a wrong type stays for the check
            table, key = name.split('.')
            filled.setdefault(table, {})[key] = value
    return deep_merge(settings, filled)


# In a workdir, as {clones.<agent>} or {team.<agent>.workdir}.
OLD_REFERENCE = re.compile(rf"(?:(?<=\{{clones\.)|(?<=\{{team\.))({'|'.join(OLD_NAMES)})(?=[.}}])")


def new_name(word, names):
    """What replaces `word` when it is an agent's name of an older kit and the new one is among `names`, else `word`."""
    new = OLD_NAMES.get(word) if isinstance(word, str) else None
    return new if new in names else word


def with_new_names(value, row=SETTINGS):
    """These settings with the new name of each agent: as a key, in a list of roles and in a reference. A key stays when
    another one of the same table has or gets the same new name, so that neither value is lost; old_names() finds it
    then."""
    if isinstance(value, dict) and isinstance(row, dict):
        names = [new_name(key, row) for key in value]
        return {key if names.count(new) > 1 else new: with_new_names(item, row.get(new))
                for new, (key, item) in zip(names, value.items())}
    if isinstance(value, list) and isinstance(row, list):
        return [new_name(item, row[0]) for item in value]
    if not isinstance(value, str):
        return value
    return OLD_REFERENCE.sub(lambda found: OLD_NAMES[found[0]], value)


def old_names(value, row=SETTINGS, path=()):
    """(where the name that an agent had in an older kit stands in these settings, what replaces it) for each. Never
    another value."""
    if isinstance(value, dict) and isinstance(row, dict):
        for key, item in value.items():
            new = new_name(key, row)
            if new != key:
                yield toml_name((*path, key)), toml_name((*path, new))
            yield from old_names(item, row.get(new), (*path, key))
    if isinstance(value, list) and isinstance(row, list):
        yield from ((f'{toml_name(path)}: {item}', new) for item in value if (new := new_name(item, row[0])) != item)
    if isinstance(value, str):
        yield from ((f'{toml_name(path)}: {old}', OLD_NAMES[old]) for old in OLD_REFERENCE.findall(value))


def agents_with_profile(settings):
    """The agents that have the setting `profile` here, each as it is called here. In an older kit that was the agent's
    name in CAO, which `team.name` and the role make now."""
    team = settings.get('team')
    if not isinstance(team, dict):
        return []
    return [agent for agent, spec in team.items()
            if new_name(agent, TeamRole) in TeamRole and isinstance(spec, dict) and 'profile' in spec]


NO_TOML_FILES = ('configuration_error: the settings are TOML now, and the TOML files of this release are not here\n'
                 'hint: put its workplace.toml and workplace.local.example.toml into the kit, then run '
                 '`bin/devloop workplace convert`')


class WrongSettingsFile(Exception):
    """The two files give no settings; the message says why. When a file could not be read or is no TOML, the error that
    says so is its cause."""


class Settings(dict):
    """The settings of one reading, with what stood in each file then: `files` is {name of the file: its tables}."""
    files = {}


def read_file(kit, name):
    try:
        with open(os.path.join(kit, name), 'rb') as fh:
            return tomllib.load(fh)
    except (OSError, ValueError) as exc:        # ValueError: also a text that is not UTF-8
        raise WrongSettingsFile(f'{name} cannot be read: {exc}') from exc


def read_settings(kit):
    """What load() gives, but what is wrong with the files is a WrongSettingsFile and ends no program."""
    if not os.path.exists(os.path.join(kit, 'workplace.toml')) and os.path.exists(os.path.join(kit, 'workplace.json')):
        raise WrongSettingsFile(NO_TOML_FILES)
    local = os.path.join(kit, 'workplace.local.toml')
    if not os.path.exists(local) and os.path.exists(os.path.join(kit, 'workplace.local.json')):
        raise WrongSettingsFile(
            'configuration_error: the settings are TOML now, and here is only workplace.local.json\n'
            'hint: `bin/devloop workplace convert` makes workplace.local.toml of it')
    shipped, own = read_file(kit, 'workplace.toml'), {}
    if os.path.exists(local):
        own = read_file(kit, 'workplace.local.toml')
        # Not in the check: most commands of a Story do not ask it.
        found = list(old_names(own))
        profiles = [('team.<role>.profile', 'team.name')] if agents_with_profile(own) else []    # one line for all
        lines = [f'{old} is from an older kit: use {new}; `bin/devloop workplace convert` changes it '
                 '(workplace.local.toml)' for old, new in found + profiles]
        if profiles and not found:
            raise WrongSettingsFile(f'configuration_error: {lines[0]}')
        if found:
            raise WrongSettingsFile('configuration_error:\n' + '\n'.join(f'- {line}' for line in lines)
                                    + '\nhint: the command refuses while a Story is open: close that Story first, with '
                                    'the kit from before the update')
    cfg = Settings(with_names_from_team_name(_prepared(deep_merge(shipped, own))))
    cfg.files = {'workplace.local.toml': own, 'workplace.toml': shipped}
    cfg['kit'] = kit
    for role in TeamRole:
        if workdir := dotted(cfg, f'team.{role}.workdir'):
            cfg['team'][role]['workdir'] = _expand(workdir, cfg)
    cfg['state_dir'] = os.path.join(kit, 'state')
    cfg['work_dir'] = os.path.join(kit, 'work')
    return cfg


def load(kit=None):
    try:
        return read_settings(kit or os.environ.get('DEVLOOP_KIT') or str(KIT_FOLDER))
    except WrongSettingsFile as exc:
        if exc.__cause__:
            raise exc.__cause__ from None
        sys.exit(str(exc))


def public_view(cfg):
    """The settings as `devloop workplace show` prints them: of the App's key only whether its file is there."""
    view = copy.deepcopy(cfg)
    app = view.get('github_app', {})
    if app.get('private_key_path'):
        app['private_key_path'] = '<set>' if os.path.exists(app['private_key_path']) else '<missing file>'
    return view


# Settings of an older kit -> what replaces them. A leftover one is reported, never guessed at.
RENAMED = {
    'team.task_reviewer': f'team.{TeamRole.FILTER} (and team.{TeamRole.FILTER_HARD})',
    'team.codex_reviewer': f'team.{TeamRole.REVIEWER} (and team.{TeamRole.REVIEWER_HARD})',
    'clones.task_reviewer': f'clones.{TeamRole.FILTER}',
    'clones.codex_reviewer': f'clones.{TeamRole.REVIEWER}',
    'checks.task_review_1': 'checks.task_filter (one review, then the filter)',
    'checks.task_review_2': 'checks.task_review',
    'paca.version': 'nothing in its place, delete it',
    **{f'team.{role}.template': 'nothing in its place, delete it' for role in TeamRole},
}


def toml_name(path):
    """A path as TOML writes it, such as paca.url: a key with other characters than these stands in quotes."""
    return '.'.join(key if re.fullmatch('[A-Za-z0-9_-]+', key) else json.dumps(key, ensure_ascii=False) for key in path)


def agent_tools_on(cfg):
    return bool((cfg.get('agent_tools') or {}).get('enabled'))


def board_on(cfg):
    return bool(dotted(cfg, 'paca.enabled'))
