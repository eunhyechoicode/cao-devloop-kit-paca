"""The settings of this install, read and checked: workplace.toml deep-merged with workplace.local.toml. The kit has
no other reader of them. Library only; the command is commands/workplace.py.

Values are never secrets: the CAO token and the GitHub App key are referenced by env-var name
or file path only.
"""
import copy
import ipaddress
import os
import re
import sys
import tomllib

from shared.kit_folder import KIT_FOLDER
from shared.paca.statuses import BoardStatus
from shared.team.roles import TeamRole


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

    return os.path.expanduser(re.sub(r'\{([a-z_][a-z0-9_.]*)\}', repl, value))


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
            cfg = _merge(cfg, tomllib.load(fh))
    cfg.pop('_about', None)
    cfg['kit'] = kit
    for path in ('github_app.private_key_path', 'cao.token_env_file'):
        parent, _, leaf = path.rpartition('.')
        node = dotted(cfg, parent)
        if isinstance(node, dict) and node.get(leaf):
            node[leaf] = os.path.expanduser(node[leaf])
    for block, name in (('paca', 'key_file'), ('paca_receiver', 'cert_file'), ('paca_receiver', 'key_file'),
                        ('paca_receiver', 'secret_file'), ('paca_receiver', 'start_secret_file')):
        value = dotted(cfg, f'{block}.{name}')
        if isinstance(value, str):   # anything else is for paca_problems() and receiver_problems() to report
            cfg[block][name] = os.path.expanduser(value)
    for role in cfg.get('clones', {}):
        cfg['clones'][role] = os.path.expanduser(cfg['clones'][role])
    for role, spec in cfg.get('team', {}).items():
        spec['workdir'] = _expand(spec.get('workdir', ''), cfg)
    cfg['state_dir'] = os.path.join(kit, 'state')
    cfg['work_dir'] = os.path.join(kit, 'work')
    return cfg


def repo_parts(cfg):
    owner, _, name = cfg['repo'].partition('/')
    if not owner or not name:
        sys.exit(f"configuration_error: repo must be 'owner/name', got {cfg['repo']!r}")
    return owner, name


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
# role: the model's own default. Codex checks a level against the model itself.
CLAUDE_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')


def effort_problems(cfg):
    errors = []
    for role, spec in (cfg.get('team') or {}).items():
        level = spec.get('effort')
        if level is None:
            continue
        if not isinstance(level, str) or not re.fullmatch(r'[a-z]+', level):
            errors.append(f'team.{role}.effort: {level!r} is not a level such as low, medium, high or xhigh')
        elif spec.get('provider') == 'claude_code' and level not in CLAUDE_EFFORTS:
            errors.append(f"team.{role}.effort: {level!r}; Claude Code knows {', '.join(CLAUDE_EFFORTS)}")
    return errors


# Settings of an older kit -> what replaces them. A leftover one is reported, never guessed at.
RENAMED = {
    'team.task_reviewer': 'team.filter (and team.filter_hard)',
    'team.codex_reviewer': 'team.reviewer (and team.reviewer_hard)',
    'clones.task_reviewer': 'clones.filter',
    'clones.codex_reviewer': 'clones.reviewer',
    'checks.task_review_1': 'checks.task_filter (one review, then the filter)',
    'checks.task_review_2': 'checks.task_review',
}


def unknown_keys(cfg):
    """The top-level keys of `cfg` that are not in the shipped workplace.toml and that load() does not add. One that
    starts with an underscore is a comment, such as `_about`, and is allowed."""
    with open(os.path.join(KIT_FOLDER, 'workplace.toml'), 'rb') as fh:
        known = {*tomllib.load(fh), 'kit', 'state_dir', 'work_dir'}
    return [key for key in cfg if key not in known and not key.startswith('_')]


# The roles that work in a clone of the repository and read its AGENTS.md.
CLONE_ROLES = tuple(role for role in TeamRole if role != TeamRole.CONDUCTOR)
# tool -> the roles that may have it (commands/agent_tools.py).
TOOL_ROLES = {'semble': CLONE_ROLES, 'chunkhound': CLONE_ROLES, 'agentsview': (TeamRole.CONDUCTOR,)}


def agent_tools_on(cfg):
    return bool((cfg.get('agent_tools') or {}).get('enabled'))


def tool_problems(cfg):
    """Errors in `agent_tools`. The search tools need a clone to search in; AgentsView shows how a
    teammate worked, which a reviewer must not know and a repository must not tell."""
    out = []
    if not agent_tools_on(cfg):
        return out
    for tool, spec in cfg['agent_tools'].items():
        if tool == 'enabled':
            continue
        if tool not in TOOL_ROLES:
            out.append(f"agent_tools.{tool}: unknown tool; known: {', '.join(TOOL_ROLES)}")
            continue
        wrong = [r for r in (spec or {}).get('roles') or [] if r not in TOOL_ROLES[tool]]
        if wrong:
            out.append(f"agent_tools.{tool}.roles: {', '.join(wrong)} cannot have it; "
                       f"possible: {', '.join(TOOL_ROLES[tool])}")
    return out


UUID = r'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}'
PACA_VERSION = 'v0.24.0'   # the one release that shared/paca/api.py is written for
# A setting of `paca` -> the form of its value, and that form in words.
PACA_FORMS = {
    'url': (r'https?://(\[[^\s/?#@]+\]|[^\s/?#@:]+)(:[0-9]+)?(/[^\s?#@]*)?',
            'an http(s) address with a host, without a login, query or fragment; a port is a number'),
    'project_id': (UUID, "the project's id (a UUID in small letters)"),
    'key_file': (r'/.+', 'an absolute path'),
    'task_prefix': (r'[A-Z0-9]{1,10}', 'one to ten capital letters and digits'),
    'version': (re.escape(PACA_VERSION), f'{PACA_VERSION}, the one supported release'),
}
PACA_NAMES = {
    'statuses': tuple(BoardStatus),
    'types': ('story', 'task', 'bug'),
    'members': tuple(TeamRole),
}
ACCOUNTS = PACA_NAMES['members'] + ('analyst',)   # who has one in paca.accounts; the Analyst's may stay empty


def paca_problems(cfg):
    """(errors, warnings) of `paca`. No message repeats a value: a key pasted into the wrong
    setting must not be printed."""
    paca = cfg.get('paca', {})
    if not isinstance(paca, dict):
        return ['paca must be an object'], []
    errors, empty = [], []

    def check(name, value, form, words):
        if value in (None, ''):
            empty.append(name)
        elif not isinstance(value, str) or not re.fullmatch(form, value):
            errors.append(f'paca.{name} must be {words}')

    for name, (form, words) in PACA_FORMS.items():
        check(name, paca.get(name), form, words)
    if paca.get('web_url') not in (None, ''):   # it may stay empty: then people open paca.url too
        check('web_url', paca['web_url'], *PACA_FORMS['url'])
    for group, keys in PACA_NAMES.items():
        values = paca.get(group, {})
        if not isinstance(values, dict):
            errors.append(f'paca.{group} must be an object')
            continue
        form, words = (UUID, "a member's id (a UUID in small letters)") if group == 'members' else (r'.*\S.*', 'a name')
        for key in keys:
            check(f'{group}.{key}', values.get(key), form, words)
        users = {}
        for key in keys:
            if values.get(key):
                users.setdefault(str(values[key]), []).append(key)
        errors += [f"paca.{group}: {', '.join(same)} must differ from each other"
                   for same in users.values() if len(same) > 1]
    return errors, [f"paca is unfinished, empty: {', '.join(empty)}"] if empty else []


def task_link(cfg, key):
    """The address that opens a Story, a draft or a task in Paca's web interface, by its key alone. '' with the board
    off, and without a usable address: a mistyped one is for paca_problems() to report, and must not be sent out.
    Read in the source of Paca v0.24.0, not tried: /<KEY> leads to the task's page."""
    address = dotted(cfg, 'paca.web_url') or dotted(cfg, 'paca.url')
    if not board_on(cfg) or not re.fullmatch(PACA_FORMS['url'][0], str(address)):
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
    return [f"paca.accounts.{role} must be an account's id (a UUID in small letters) that is there once: it is not the "
            "account's id as a member" for role, value in ids.items()
            if value and (not re.fullmatch(UUID, str(value)) or used.count(value) > 1)]


def mcp_problems(cfg):
    """Errors of `paca.mcp`, how the conductor's MCP server for the board is run (commands/paca_mcp.py)."""
    mcp = dotted(cfg, 'paca.mcp')
    return [f'paca.mcp.{name} must be {words}' for name, form, words in (
        ('runner', r'\S.*', 'the program that runs a package, such as npx'),
        ('package', r'(@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*', "the package's name without a version"),
        ('version', r'[0-9]+\.[0-9]+\.[0-9]+', f'one exact version, such as {PACA_VERSION[1:]}, no range and no tag'))
            if not re.fullmatch(form, str(dotted(mcp, name, '')))]


def receiver_problems(cfg):
    """(errors, warnings) of `paca_receiver`, the settings of services/paca_receiver/. No message repeats a
    value here either."""
    receiver = cfg.get('paca_receiver', {})
    if not isinstance(receiver, dict):
        return ['paca_receiver must be an object'], []
    errors, empty = [], []

    def check(name, good, words):
        value = receiver.get(name)
        if value in (None, ''):
            empty.append(name)
        elif not good(value):
            errors.append(f'paca_receiver.{name} must be {words}')

    def ipv4(value):
        try:
            return isinstance(value, str) and ipaddress.IPv4Address(value)
        except ValueError:
            return False

    check('address', ipv4, 'an IPv4 address')
    if receiver.get('address') == '0.0.0.0' and receiver.get('listen_on_every_interface') is not True:
        errors.append('paca_receiver.address means every interface of this machine: name one, or set '
                      'paca_receiver.listen_on_every_interface to true')
    check('port', lambda value: type(value) is int and 0 < value < 65536, 'a whole number from 1 to 65535')
    check('path', lambda value: isinstance(value, str) and re.fullmatch(r'/(?!/)[A-Za-z0-9._~/-]*', value),
          'a path such as /paca, with one slash first and no query')
    for name in ('cert_file', 'key_file', 'secret_file', 'start_secret_file'):
        if name != 'start_secret_file' or receiver.get(name):   # it may stay empty: then no request starts a draft
            check(name, lambda value: isinstance(value, str) and value.startswith('/'), 'an absolute path')
    for name in ('max_body_bytes', 'max_age_seconds', 'read_interval_seconds', 'open_within_seconds'):
        check(name, lambda value: type(value) is int and value > 0, 'a whole number above 0')
    return errors, [f"paca_receiver is unfinished, empty: {', '.join(empty)}"] if empty else []


def board_on(cfg):
    return bool(dotted(cfg, 'paca.enabled'))


def problems(cfg, board=True):
    """(errors, warnings): settings that would make the loop do the wrong thing, and settings
    that are merely unfinished; without `board`, not those that only the board needs. Pure; nothing is read
    from Paca or GitHub."""
    errors, warnings = [], []
    policy = cfg.get('merge_policy') or {}
    approvers = policy.get('approvers') or []
    if policy.get('default', 'auto') != 'auto':
        errors.append("merge_policy.default: only 'auto' exists")
    if policy.get('require_current_head', True) is not True:
        errors.append('merge_policy.require_current_head: must stay true; an approval counts only '
                      'for the commit it was given on')
    bot = (dotted(cfg, 'github_app.bot_login') or '').lower()
    for login in approvers:
        if login.lower() == (cfg.get('owner_login') or '').lower():
            errors.append(f'merge_policy.approvers: {login} is owner_login, the pull request author; '
                          'GitHub does not let an author approve')
        elif login.lower() == bot or login.endswith('[bot]'):
            errors.append(f'merge_policy.approvers: {login} is a bot, not a person')
    if not approvers:
        warnings.append('merge_policy.approvers is empty: a pull request over max_changed_lines stops '
                        'with ESCALATE_SIZE, and nobody can release it')

    for old, new in RENAMED.items():
        if dotted(cfg, old) is not None:
            errors.append(f'{old} is from an older kit: use {new}')
    errors += [f'{key} is no setting of this kit: delete it, or correct its name' for key in unknown_keys(cfg)]
    for role in TeamRole:
        if role not in (cfg.get('team') or {}):
            errors.append(f'team.{role} is missing: each lane needs its developer, reviewer and filter')
    if not dotted(cfg, 'clones.conductor'):
        warnings.append('clones.conductor is empty: the conductor reads the code there before it writes '
                        "a task's approach")

    if board or not isinstance(cfg.get('paca'), dict):   # the switch itself is in `paca`
        for found in (paca_problems(cfg), receiver_problems(cfg)):
            errors += found[0]
            warnings += found[1]
        errors += account_problems(cfg)
    if board_on(cfg):
        errors += mcp_problems(cfg)
    errors += tool_problems(cfg)
    errors += effort_problems(cfg)
    if os.environ.get('CLAUDE_CODE_EFFORT_LEVEL'):
        warnings.append('CLAUDE_CODE_EFFORT_LEVEL is set here: in an agent it wins over the effort '
                        'in team.<role>.effort')

    return errors, warnings


def require_valid(cfg, board=True):
    """Stop before any work starts on settings that contradict each other."""
    errors, _ = problems(cfg, board)
    if errors:
        sys.exit('configuration_error:\n' + '\n'.join(f'- {e}' for e in errors))
