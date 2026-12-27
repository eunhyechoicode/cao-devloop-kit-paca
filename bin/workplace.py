#!/usr/bin/env python3
"""One place for this install's values: workplace.json deep-merged with workplace.local.json.

  workplace.py show                      print the merged, non-secret values
  workplace.py get <dotted.key>          print one value (JSON for objects)
  workplace.py link <KEY>                print the address that opens a Story, draft or task in Paca
  workplace.py check                     report settings that are wrong, unfinished or from an
                                         older kit; exit 1 on any ERROR
  workplace.py render <tmpl> <out> --role <role>
                                         fill a {{TOKEN}} profile template for one team role
  workplace.py policies                  fill the policies of the kit's Paca roles with the ids of paca.accounts,
                                         into state/paca-policies (see paca-policies/README.md)

Every other script imports load() from here, so the kit has exactly one config reader.
Values are never secrets: the CAO token and the GitHub App key are referenced by env-var name
or file path only.
"""
import argparse
import copy
import ipaddress
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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


def load(kit=None):
    kit = kit or os.environ.get('DEVLOOP_KIT') or KIT
    with open(os.path.join(kit, 'workplace.json')) as fh:
        cfg = json.load(fh)
    local = os.path.join(kit, 'workplace.local.json')
    if os.path.exists(local):
        with open(local) as fh:
            cfg = _merge(cfg, json.load(fh))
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


def effort_block(spec, indent=''):
    """The profile lines that set a role's reasoning effort, or '' when the role sets none."""
    level = spec.get('effort')
    if not level:
        return ''
    if spec.get('provider') == 'codex':
        return f'{indent}codexConfig:\n{indent}  model_reasoning_effort: "{level}"'
    return f'{indent}claudeConfig:\n{indent}  effort: "{level}"'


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


def team_table(cfg):
    """The team as Markdown table rows: role, model, effort."""
    return '\n'.join(f"| `{role}` | {spec['label']} | {spec.get('effort') or 'model default'} |"
                     for role, spec in cfg['team'].items())


def paca_tokens(cfg):
    """The conductor's MCP server for the board and its tools, as lines of the profile; '' with the board off."""
    if not board_on(cfg):
        return {'PACA_TOOLS': '', 'PACA_MCP_BLOCK': ''}
    from paca_mcp import TOOLS   # it imports this module
    return {'PACA_TOOLS': '\n'.join(f'  - "@paca/{tool}"' for tool in TOOLS),
            'PACA_MCP_BLOCK': f"  paca:\n    type: stdio\n    command: {cfg['kit']}/bin/paca_mcp.py\n    args: []"}


def policy_tokens(cfg):
    """What the templates in paca-policies/ name: the project, and accounts as the members of a JSON list."""
    ids = {role: dotted(cfg, f'paca.accounts.{role}') for role in ACCOUNTS}

    def accounts(*roles):
        return ', '.join(f'"{ids[role]}"' for role in roles if ids[role])
    return {'PACA_PROJECT': dotted(cfg, 'paca.project_id', ''), 'CONDUCTOR_ACCOUNT': accounts('conductor'),
            'TEAM_ACCOUNTS': accounts(*PACA_NAMES['members']), 'DRAFT_ACCOUNTS': accounts('conductor', 'analyst'),
            'OTHER_ACCOUNTS': accounts(*ACCOUNTS[1:])}


def tokens_for(cfg, role):
    spec = cfg['team'][role]
    return {
        'KIT': cfg['kit'],
        'REPO': cfg['repo'],
        'OWNER_LOGIN': cfg['owner_login'],
        'BASE_BRANCH': cfg['base_branch'],
        'ROLE': role,
        'PROFILE': spec['profile'],
        'PROVIDER': spec['provider'],
        'MODEL': spec['model'],
        'MODEL_LABEL': spec['label'],
        'EFFORT_BLOCK': effort_block(spec),
        'WORKDIR': spec['workdir'],
        'CAO_TOKEN_ENV': dotted(cfg, 'cao.token_env') or 'CAO_AUTH_LOCAL_TOKEN',
        **paca_tokens(cfg),
        **policy_tokens(cfg),
        'LANE': lane_of(role),
        'EFFORT': spec.get('effort') or 'model default',
        'TEAM_TABLE': team_table(cfg),
    }


def template_path(cfg, role):
    """The profile template of a role. Two roles of one kind share it: `template` names it."""
    spec = cfg['team'][role]
    return os.path.join(cfg['kit'], 'agents', f"{spec.get('template') or spec['profile']}.md.tmpl")


def render(cfg, template_path, role):
    with open(template_path) as fh:
        text = fh.read()
    values = tokens_for(cfg, role)
    # A token alone on its line that has no value (EFFORT_BLOCK of a role without an effort, for
    # example) takes its line with it.
    text = re.sub(r'^\{\{([A-Z_]+)\}\}\n', lambda m: '' if values.get(m.group(1)) == '' else m.group(0),
                  text, flags=re.M)
    out = re.sub(r'\{\{([A-Z_]+)\}\}', lambda m: values.get(m.group(1), m.group(0)), text)
    left = re.findall(r'\{\{[A-Z_]+\}\}', out)
    if left:
        sys.exit(f'LEFT {sorted(set(left))} in {template_path}')
    return re.sub(r'\n{3,}', '\n\n', out)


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
    """The top-level keys of `cfg` that are not in the shipped workplace.json and that load() does not add. One that
    starts with an underscore is a comment, such as `_about`, and is allowed."""
    with open(os.path.join(KIT, 'workplace.json')) as fh:
        known = {*json.load(fh), 'kit', 'state_dir', 'work_dir'}
    return [key for key in cfg if key not in known and not key.startswith('_')]


# A task runs in one lane. Each lane has its own developer, reviewer and filter; the hard lane's
# role carries the suffix.
LANES = ('normal', 'hard')
JOBS = ('developer', 'reviewer', 'filter')


def lane_role(job, lane):
    return job if lane == 'normal' else f'{job}_{lane}'


def lane_of(role):
    return 'hard' if role.endswith('_hard') else 'normal'


# The roles that work in a clone of the repository and read its AGENTS.md.
CLONE_ROLES = tuple(lane_role(job, lane) for job in JOBS for lane in LANES)
# tool -> the roles that may have it (bin/agent_tools.py).
TOOL_ROLES = {'semble': CLONE_ROLES, 'chunkhound': CLONE_ROLES, 'agentsview': ('conductor',)}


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
    'statuses': ('refinement', 'backlog', 'todo', 'in_progress', 'review', 'done'),
    'types': ('story', 'task', 'bug'),
    'members': ('conductor',) + CLONE_ROLES,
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
    """Errors of `paca.mcp`, how the conductor's MCP server for the board is run (bin/paca_mcp.py)."""
    mcp = dotted(cfg, 'paca.mcp')
    return [f'paca.mcp.{name} must be {words}' for name, form, words in (
        ('runner', r'\S.*', 'the program that runs a package, such as npx'),
        ('package', r'(@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*', "the package's name without a version"),
        ('version', r'[0-9]+\.[0-9]+\.[0-9]+', f'one exact version, such as {PACA_VERSION[1:]}, no range and no tag'))
            if not re.fullmatch(form, str(dotted(mcp, name, '')))]


def receiver_problems(cfg):
    """(errors, warnings) of `paca_receiver`, the settings of paca-receiver/. No message repeats a value here either."""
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
    for role in ('conductor',) + CLONE_ROLES:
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


def write_policies(cfg):
    """Fill the templates in paca-policies/. Nothing is sent to Paca: a person puts the files there."""
    require_valid(cfg)
    needed = ['project_id'] + [f'accounts.{role}' for role in PACA_NAMES['members']]
    empty = [f'paca.{name}' for name in needed if not dotted(cfg, f'paca.{name}')]
    if empty:
        sys.exit(f"configuration_error: empty: {', '.join(empty)}")
    out = os.path.join(cfg['state_dir'], 'paca-policies')
    os.makedirs(out, exist_ok=True)
    for name in ('conductor.json', 'team.json'):
        text = render(cfg, os.path.join(cfg['kit'], 'paca-policies', f'{name}.tmpl'), 'conductor')
        with open(os.path.join(out, name), 'w') as fh:
            fh.write(text)
        print(f'WROTE {os.path.join(out, name)}')


SECRET_KEYS = ('token', 'key', 'secret', 'password')


def public_view(cfg):
    view = copy.deepcopy(cfg)
    app = view.get('github_app', {})
    if app.get('private_key_path'):
        app['private_key_path'] = '<set>' if os.path.exists(app['private_key_path']) else '<missing file>'
    return view


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('show')
    sub.add_parser('check')
    g = sub.add_parser('get')
    g.add_argument('key')
    sub.add_parser('link').add_argument('key')
    r = sub.add_parser('render')
    r.add_argument('template')
    r.add_argument('out')
    r.add_argument('--role', required=True)
    sub.add_parser('policies')
    args = ap.parse_args()
    cfg = load()
    if args.cmd == 'show':
        print(json.dumps(public_view(cfg), indent=2, ensure_ascii=False))
    elif args.cmd == 'check':
        errors, warnings = problems(cfg, board_on(cfg))
        for line in errors:
            print(f'ERROR {line}')
        for line in warnings:
            print(f'WARN {line}')
        print(f'{"INVALID" if errors else "OK"} errors={len(errors)} warnings={len(warnings)}')
        sys.exit(1 if errors else 0)
    elif args.cmd == 'get':
        value = dotted(cfg, args.key)
        if value is None:
            sys.exit(f'no such key: {args.key}')
        print(json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value)
    elif args.cmd == 'link':
        print(task_link(cfg, args.key) or 'NO_LINK the board is off, or paca.web_url (or else paca.url) has no usable address')
    elif args.cmd == 'render':
        if args.role not in cfg['team']:
            sys.exit(f'unknown role {args.role!r}; roles: {sorted(cfg["team"])}')
        text = render(cfg, args.template, args.role)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, 'w') as fh:
            fh.write(text)
        print(f'RENDERED {args.out}')
    elif args.cmd == 'policies':
        write_policies(cfg)


if __name__ == '__main__':
    main()
