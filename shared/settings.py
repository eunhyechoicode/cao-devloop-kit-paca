"""The settings of this install, read and checked: workplace.toml deep-merged with workplace.local.toml. The kit has
no other reader of them. Library only; the command is commands/workplace.py.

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
from shared.team.roles import OLD_NAMES, OLD_PROFILES, Provider, TeamRole


class GateMode(StrEnum):
    """What the merge gate does when every condition holds."""
    ACT = 'act'
    OBSERVE = 'observe'     # it only says when it would switch auto-merge on


# The roles that work in a clone of the repository and read its AGENTS.md.
CLONE_ROLES = tuple(role for role in TeamRole if role != TeamRole.CONDUCTOR)
# tool -> the roles that may have it (commands/agent_tools.py). The search tools need a clone to search in; AgentsView
# shows how a teammate worked, which a reviewer must not know and a repository must not tell.
TOOL_ROLES = {'semble': CLONE_ROLES, 'chunkhound': CLONE_ROLES, 'agentsview': (TeamRole.CONDUCTOR,)}
PACA_VERSION = 'v0.24.0'   # the one release that shared/paca/api.py is written for
PACA_NAMES = {
    'statuses': tuple(BoardStatus),
    'types': ('story', 'task', 'bug'),
    'members': tuple(TeamRole),
}
ACCOUNTS = PACA_NAMES['members'] + ('analyst',)   # who has one in paca.accounts; the Analyst's may stay empty

# What a row of SETTINGS, below, can say:
#   Text(form, words)   a text of this form, a regular expression, which the words describe; with `int` also a number
#   a range             a whole number in it; one that ends with sys.maxsize has no highest value
#   an enum, a tuple    one of its values
#   [row]               a list, each of it as the row says
#   {key: row}          a table
Text = namedtuple('Text', 'form words also', defaults=(str,))
SWITCH = (True, False)
FROM_0, FROM_1 = range(sys.maxsize), range(1, sys.maxsize)
ANY_TEXT = Text(r'(?s:.*)', 'a text')
NAME = Text(r'.*\S.*', 'a text that is not empty')
# CAO makes a window's name of a profile's, a hyphen and four more characters, 64 in all.
PROFILE = Text(r'[A-Za-z0-9_][A-Za-z0-9_-]{0,58}', 'at most 59 letters, digits, _ and -, and not begin with -')
# The same rule in a row of its own: what was a profile's name in an older kit may name a program.
PROGRAM = PROFILE._replace(words=f'a name of {PROFILE.words}')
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
        'mcp': {
            'runner': Text(r'\S.*', 'the program that runs a package, such as npx'),
            'package': Text(r'(@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*', "the package's name without a version"),
            'version': Text(r'[0-9]+\.[0-9]+\.[0-9]+',
                            f'one exact version, such as {PACA_VERSION[1:]}, no range and no tag'),
        },
        'statuses': dict.fromkeys(PACA_NAMES['statuses'], Text(r'.*\S.*', 'a name')),
        'types': dict.fromkeys(PACA_NAMES['types'], Text(r'.*\S.*', 'a name')),
        'members': dict.fromkeys(PACA_NAMES['members'], Text(UUID, "a member's id (a UUID in small letters)")),
        'accounts': dict.fromkeys(ACCOUNTS, Text(f'({UUID})?', "an account's id (a UUID in small letters)")),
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
    'team': dict.fromkeys(TeamRole, {
        'profile': PROFILE,
        'provider': Provider,
        'model': NAME,
        'label': NAME,
        'effort': Text(r'[a-z]*', "a level such as low, medium, high or xhigh, or empty: the model's default"),
        'workdir': ANY_TEXT,
    }),
    'watch': {
        'name': PROGRAM,
        'interval_seconds': FROM_1,
        'idle_no_report_seconds': FROM_0,
        'processing_stall_seconds': FROM_0,
        'renotify_seconds': FROM_0,
        'poll_error_limit': FROM_1,
        'notify_webhook_env': ANY_TEXT,
        'notify_command': ANY_TEXT,
    },
}
MAY_BE_MISSING = ('effort',)                # of a role
ADDED = ('kit', 'state_dir', 'work_dir')    # by load(); no settings
BOARD = ('paca', 'paca_receiver')           # only the board needs them; what is empty there is not filled in yet


def _merge(base, extra):
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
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
    wrong value stays as it is, for problems() to report."""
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


# In a workdir, as {clones.<agent>} or {team.<agent>.workdir}.
OLD_REFERENCE = re.compile(rf"(?:(?<=\{{clones\.)|(?<=\{{team\.))({'|'.join(OLD_NAMES)})(?=[.}}])")


def new_name(word, names):
    """What replaces `word` when it is an agent's name of an older kit and the new one is among `names`, else `word`."""
    new = OLD_NAMES.get(word) if isinstance(word, str) else None
    return new if new in names else word


def with_new_names(value, row=SETTINGS):
    """These settings with the new name of each agent: as a key, in a list of roles and in a reference; and of its
    profile. A key whose new name is in the same table too stays, so that neither value is lost; old_names() finds it
    then."""
    if isinstance(value, dict) and isinstance(row, dict):
        return {key if (new := new_name(key, row)) in value else new: with_new_names(item, row.get(new))
                for key, item in value.items()}
    if isinstance(value, list) and isinstance(row, list):
        return [new_name(item, row[0]) for item in value]
    if not isinstance(value, str):
        return value
    if row == PROFILE:
        return OLD_PROFILES.get(value, value)
    return OLD_REFERENCE.sub(lambda found: OLD_NAMES[found[0]], value)


def old_names(value, row=SETTINGS, path=()):
    """(where the name that an agent or its profile had in an older kit stands in these settings, what replaces it) for
    each. Never another value."""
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
        if row == PROFILE and value in OLD_PROFILES:
            yield f'{toml_name(path)}: {value}', OLD_PROFILES[value]


NO_TOML_FILES = ('configuration_error: the settings are TOML now, and the TOML files of this release are not here\n'
                 'hint: put its workplace.toml and workplace.local.example.toml into the kit, then run '
                 '`bin/devloop workplace convert`')


def load(kit=None):
    kit = kit or os.environ.get('DEVLOOP_KIT') or str(KIT_FOLDER)
    if not os.path.exists(os.path.join(kit, 'workplace.toml')) and os.path.exists(os.path.join(kit, 'workplace.json')):
        sys.exit(NO_TOML_FILES)
    local = os.path.join(kit, 'workplace.local.toml')
    if not os.path.exists(local) and os.path.exists(os.path.join(kit, 'workplace.local.json')):
        sys.exit('configuration_error: the settings are TOML now, and here is only workplace.local.json\n'
                 'hint: `bin/devloop workplace convert` makes workplace.local.toml of it')
    with open(os.path.join(kit, 'workplace.toml'), 'rb') as fh:
        cfg = tomllib.load(fh)
    if os.path.exists(local):
        with open(local, 'rb') as fh:
            own = tomllib.load(fh)
        if found := list(old_names(own)):       # not in problems(): most commands of a Story do not ask it
            sys.exit('configuration_error:\n' + '\n'.join(
                f'- {old} is from an older kit: use {new}; `bin/devloop workplace convert` changes it '
                '(workplace.local.toml)' for old, new in found) + '\nhint: the command refuses while a Story is open: '
                'close that Story first, with the kit from before the update')
        cfg = _merge(cfg, own)
    cfg = _prepared(cfg)
    cfg['kit'] = kit
    for role in TeamRole:
        if workdir := dotted(cfg, f'team.{role}.workdir'):
            cfg['team'][role]['workdir'] = _expand(workdir, cfg)
    cfg['state_dir'] = os.path.join(kit, 'state')
    cfg['work_dir'] = os.path.join(kit, 'work')
    return cfg


def cao_token(cfg):
    """The CAO server token, from the named env var or from an env file. Never printed."""
    name = dotted(cfg, 'cao.token_env') or 'CAO_AUTH_LOCAL_TOKEN'
    if os.environ.get(name):
        return os.environ[name]
    path = dotted(cfg, 'cao.token_env_file')
    if path and os.path.exists(path):
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if line.startswith(name + '='):
                    return line.split('=', 1)[1].strip().strip('"').strip("'")
    return ''


# Reasoning effort per provider. Claude Code passes it as `--effort` (from the profile's
# claudeConfig.effort); Codex as `-c model_reasoning_effort=` (from codexConfig). No `effort` in a
# role, or an empty one: the model's own default. Codex checks a level against the model itself.
CLAUDE_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')


def effort_problems(cfg):
    return [error_line(cfg, ('team', role, 'effort'), f'must be {in_words(CLAUDE_EFFORTS)} for Claude Code, or empty')
            for role, spec in cfg['team'].items()
            if spec['provider'] == Provider.CLAUDE_CODE and spec.get('effort') and spec['effort'] not in CLAUDE_EFFORTS]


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


def fits(row, value):
    """Does this row of SETTINGS allow the value?"""
    if isinstance(row, dict):
        return isinstance(value, dict)
    if isinstance(row, list):
        return isinstance(value, list) and all(fits(row[0], item) for item in value)
    if isinstance(row, range):      # for Python true is a number too
        return type(value) is int and value >= row.start and (value < row.stop or row.stop == sys.maxsize)
    if isinstance(row, Text):
        return type(value) in (str, row.also) and bool(re.fullmatch(row.form, str(value)))
    return type(value) in (str, bool) and value in row


def in_words(row):
    """What this row of SETTINGS allows."""
    if isinstance(row, dict):
        return 'a table'
    if isinstance(row, list):
        return f'a list, each of it {in_words(row[0])}'
    if isinstance(row, range):
        return f'a whole number from {row.start}' + (f' to {row[-1]}' if row.stop < sys.maxsize else '')
    if isinstance(row, Text):
        return row.words
    *most, last = map(json.dumps, row)      # true, false and texts as TOML writes them
    return f"{', '.join(most)} or {last}" if most else last


def file_of(cfg, path):
    """The name of the file that gives this setting its value, or None when it is in neither."""
    for name in ('workplace.local.toml', 'workplace.toml'):
        file = os.path.join(cfg.get('kit') or KIT_FOLDER, name)
        if os.path.exists(file):
            with open(file, 'rb') as fh:
                node = tomllib.load(fh)
            for key in path:
                node = node.get(key) if isinstance(node, dict) else None
            if node is not None:
                return name
    return None


def wrong_settings(cfg, table, rows=SETTINGS, path=()):
    """(path, what is wrong) of each setting in `table` that is not as its row says; '' when it is only not filled in
    yet."""
    for key in [key for key in table if key not in rows]:
        here, name = (*path, key), toml_name((*path, key))
        if name in RENAMED:
            yield here, f'is from an older kit: use {RENAMED[name]}'
        elif name not in ADDED or file_of(cfg, here):
            yield here, f"is no setting of this kit: delete it, or correct its name; known here: {', '.join(rows)}"
    for key, row in rows.items():
        here, value = (*path, key), table.get(key)
        if key not in table:
            if key not in MAY_BE_MISSING:
                yield here, f'is missing: it must be {in_words(row)}'
            continue
        if fits(row, value):
            if isinstance(row, dict):
                yield from wrong_settings(cfg, value, row, here)
            continue
        if value == '' and isinstance(row, (Text, range)) and here[0] in BOARD and here[1] != 'mcp':
            yield here, ''
            continue
        unknown_word = f', not {value!r}' if isinstance(row, type) and isinstance(value, str) else ''
        yield here, f'must be {in_words(row)}{unknown_word}'


def error_line(cfg, path, what):
    return f"{toml_name(path)} {what} ({file_of(cfg, path) or 'workplace.toml'})"


def has_row(path):
    """Is there a setting or a table of this name?"""
    rows = SETTINGS
    for key in path[:-1]:
        rows = rows[key]
    return path[-1] in rows


def table_problems(cfg, *tables):
    """(errors, the names of what is not filled in yet) of these tables. No line repeats a value, except a word that is
    not in an enum: a key pasted into the wrong setting must not be printed."""
    found = [(path, what) for path, what in wrong_settings(cfg, cfg)
             if path[0] in tables and (path[:2] != ('paca', 'mcp') or board_on(cfg) or not has_row(path))]
    return ([error_line(cfg, path, what) for path, what in found if what],
            [toml_name(path[1:]) for path, what in found if not what])


def agent_tools_on(cfg):
    return bool((cfg.get('agent_tools') or {}).get('enabled'))


def paca_problems(cfg):
    """(errors, warnings) of `paca`."""
    errors, empty = table_problems(cfg, 'paca')
    for group, keys in PACA_NAMES.items():
        users = {}
        for key in keys:
            if value := dotted(cfg, f'paca.{group}.{key}'):
                users.setdefault(str(value), []).append(key)
        errors += [f"paca.{group}: {', '.join(same)} must differ from each other"
                   for same in users.values() if len(same) > 1]
    return errors, [f"paca is unfinished, empty: {', '.join(empty)}"] if empty else []


def task_link(cfg, key):
    """The address that opens a Story, a draft or a task in Paca's web interface, by its key alone. '' with the board
    off, and without a usable address: a mistyped one is for paca_problems() to report, and must not be sent out.
    Read in the source of Paca v0.24.0, not tried: /<KEY> leads to the task's page."""
    address = dotted(cfg, 'paca.web_url') or dotted(cfg, 'paca.url')
    if not board_on(cfg) or not re.fullmatch(ADDRESS, str(address)):
        return ''
    return f"{address.rstrip('/')}/{key}"


def board_links(cfg):
    """May Paca's address be on GitHub, in the task records and in alerts?"""
    return dotted(cfg, 'doc_tasks.board_links') is True


def for_github(cfg, text):
    """The text with Paca's own addresses replaced by "(board)", unless board_links(): a text from the board, such as
    a task's title, may hold one. This helps against a slip: another spelling of the address stays."""
    found = [str(dotted(cfg, f'paca.{name}') or '').rstrip('/') for name in ('web_url', 'url')]
    found = sorted(filter(None, found), key=len, reverse=True)   # one may begin with the other
    if board_links(cfg) or not found:
        return text
    # Another address may only begin like ours: it stays when a letter or a digit follows, directly or after one dot or
    # some hyphens, and then any underscores. An underscore alone may close an emphasis.
    return re.sub(f"(?:{'|'.join(map(re.escape, found))})" + r'(?!(?:\.|-+)?_*[^\W_])', '(board)', text, flags=re.I | re.A)


def account_problems(cfg):
    """Errors of `paca.accounts`, the accounts behind paca.members. Only the policies name them, so an empty one
    matters to write_policies() alone."""
    ids = {role: dotted(cfg, f'paca.accounts.{role}') for role in ACCOUNTS}
    used = [*ids.values(), *(dotted(cfg, f'paca.members.{role}') for role in PACA_NAMES['members'])]
    return [error_line(cfg, ('paca', 'accounts', role),
                       "must be an account's id that is there once: it is not the account's id as a member")
            for role, value in ids.items() if value and used.count(value) > 1]


def receiver_problems(cfg):
    """(errors, warnings) of `paca_receiver`, the settings of services/paca_receiver/."""
    errors, empty = table_problems(cfg, 'paca_receiver')
    if dotted(cfg, 'paca_receiver.address') == '0.0.0.0' \
            and dotted(cfg, 'paca_receiver.listen_on_every_interface') is False:
        errors.append(error_line(cfg, ('paca_receiver', 'address'), 'means every interface of this machine: name one, '
                                 'or set paca_receiver.listen_on_every_interface to true'))
    return errors, [f"paca_receiver is unfinished, empty: {', '.join(empty)}"] if empty else []


def board_on(cfg):
    return bool(dotted(cfg, 'paca.enabled'))


def problems(cfg, board=True):
    """(errors, warnings): settings that would make the loop do the wrong thing, and settings
    that are merely unfinished; without `board`, not those that only the board needs. Nothing is read from Paca
    or GitHub."""
    errors, warnings = table_problems(cfg, *(key for key in {**SETTINGS, **cfg} if key not in BOARD))
    if not errors:      # settings are compared with each other only when each is right by itself
        bot = cfg['github_app']['bot_login'].lower()
        for login in cfg['merge_policy']['approvers']:
            if login.lower() == cfg['owner_login'].lower():
                errors.append(f'merge_policy.approvers: {login} is owner_login, the pull request author; '
                              'GitHub does not let an author approve')
            elif login.lower() == bot or login.endswith('[bot]'):
                errors.append(f'merge_policy.approvers: {login} is a bot, not a person')
        errors += effort_problems(cfg)
    if not dotted(cfg, 'merge_policy.approvers'):
        warnings.append('merge_policy.approvers is empty: a pull request over max_changed_lines stops '
                        'with ESCALATE_SIZE, and nobody can release it')
    if not dotted(cfg, f'clones.{TeamRole.CONDUCTOR}'):
        warnings.append(f'clones.{TeamRole.CONDUCTOR} is empty: the conductor reads the code there before it writes '
                        "a task's approach")

    if board or not fits(SWITCH, dotted(cfg, 'paca.enabled')):      # the switch itself is in `paca`
        for found in (paca_problems(cfg), receiver_problems(cfg)):
            errors += found[0]
            warnings += found[1]
        errors += account_problems(cfg)
    else:       # a name that has no row is wrong with the board off too
        errors += [error_line(cfg, path, what) for path, what in wrong_settings(cfg, cfg)
                   if path[0] in BOARD and not has_row(path)]
    if os.environ.get('CLAUDE_CODE_EFFORT_LEVEL'):
        warnings.append('CLAUDE_CODE_EFFORT_LEVEL is set here: in an agent it wins over the effort '
                        'in team.<role>.effort')

    return errors, warnings


def require_valid(cfg, board=True):
    """Stop before any work starts on settings that contradict each other."""
    errors, _ = problems(cfg, board)
    if errors:
        sys.exit('configuration_error:\n' + '\n'.join(f'- {e}' for e in errors))
