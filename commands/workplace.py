#!/usr/bin/env python3
"""One place for this install's values: workplace.json deep-merged with workplace.local.json.

  devloop workplace show                 print the merged, non-secret values
  devloop workplace get <dotted.key>     print one value (JSON for objects)
  devloop workplace link <KEY>           print the address that opens a Story, draft or task in Paca
  devloop workplace check                report settings that are wrong, unfinished or from an
                                         older kit; exit 1 on any ERROR
  devloop workplace render <tmpl> <out> --role <role>
                                         fill a {{TOKEN}} profile template for one team role
  devloop workplace policies             fill the policies of the kit's Paca roles with the ids of paca.accounts,
                                         into state/paca-policies (see setup/paca_policies/README.md)

Every other script imports load() from shared/settings.py, so the kit has exactly one config reader.
Values are never secrets: the CAO token and the GitHub App key are referenced by env-var name
or file path only.
"""
import argparse
import copy
import json
import os
import re
import sys

from shared.settings import ACCOUNTS, PACA_NAMES, board_on, dotted, load, problems, require_valid, task_link
from shared.team.roles import Lane, TeamRole


def effort_block(spec, indent=''):
    """The profile lines that set a role's reasoning effort, or '' when the role sets none."""
    level = spec.get('effort')
    if not level:
        return ''
    if spec.get('provider') == 'codex':
        return f'{indent}codexConfig:\n{indent}  model_reasoning_effort: "{level}"'
    return f'{indent}claudeConfig:\n{indent}  effort: "{level}"'


def team_table(cfg):
    """The team as Markdown table rows: role, model, effort."""
    return '\n'.join(f"| `{role}` | {spec['label']} | {spec.get('effort') or 'model default'} |"
                     for role, spec in cfg['team'].items())


def paca_tokens(cfg):
    """The conductor's MCP server for the board and its tools, as lines of the profile; '' with the board off."""
    if not board_on(cfg):
        return {'PACA_TOOLS': '', 'PACA_MCP_BLOCK': ''}
    from commands.paca_mcp import TOOLS   # needed only with the board on
    return {'PACA_TOOLS': '\n'.join(f'  - "@paca/{tool}"' for tool in TOOLS),
            'PACA_MCP_BLOCK': f"  paca:\n    type: stdio\n    command: {cfg['kit']}/bin/devloop\n    args: [paca_mcp]"}


def policy_tokens(cfg):
    """What the templates in setup/paca_policies/ name: the project, and accounts as the members of a JSON list."""
    ids = {role: dotted(cfg, f'paca.accounts.{role}') for role in ACCOUNTS}

    def accounts(*roles):
        return ', '.join(f'"{ids[role]}"' for role in roles if ids[role])
    return {'PACA_PROJECT': dotted(cfg, 'paca.project_id', ''),
            'CONDUCTOR_ACCOUNT': accounts(TeamRole.CONDUCTOR),
            'TEAM_ACCOUNTS': accounts(*PACA_NAMES['members']),
            'DRAFT_ACCOUNTS': accounts(TeamRole.CONDUCTOR, 'analyst'),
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
    return os.path.join(cfg['kit'], 'agents', 'profiles', f"{spec.get('template') or spec['profile']}.md.tmpl")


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


def lane_of(role):
    return Lane.HARD if role.endswith('_hard') else Lane.NORMAL


def write_policies(cfg):
    """Fill the templates in setup/paca_policies/. Nothing is sent to Paca: a person puts the files there."""
    require_valid(cfg)
    needed = ['project_id'] + [f'accounts.{role}' for role in PACA_NAMES['members']]
    empty = [f'paca.{name}' for name in needed if not dotted(cfg, f'paca.{name}')]
    if empty:
        sys.exit(f"configuration_error: empty: {', '.join(empty)}")
    out = os.path.join(cfg['state_dir'], 'paca-policies')
    os.makedirs(out, exist_ok=True)
    for name in ('conductor.json', 'team.json'):
        text = render(cfg, os.path.join(cfg['kit'], 'setup', 'paca_policies', f'{name}.tmpl'),
                      TeamRole.CONDUCTOR)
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
