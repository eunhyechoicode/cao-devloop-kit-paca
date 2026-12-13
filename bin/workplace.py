#!/usr/bin/env python3
"""One place for this install's values: workplace.json deep-merged with workplace.local.json.

  workplace.py show                      print the merged, non-secret values
  workplace.py get <dotted.key>          print one value (JSON for objects)
  workplace.py render <tmpl> <out> --role <role>
                                         fill a {{TOKEN}} profile template for one team role

Every other script imports load() from here, so the kit has exactly one config reader.
Values are never secrets: the CAO token and the GitHub App key are referenced by env-var name
or file path only.
"""
import argparse
import copy
import json
import os
import re
import sys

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
    for path in ('github_app.private_key_path', 'cao.token_env_file', 'jira.headers_helper'):
        parent, _, leaf = path.rpartition('.')
        node = dotted(cfg, parent)
        if isinstance(node, dict) and node.get(leaf):
            node[leaf] = os.path.expanduser(node[leaf])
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


def jira_mcp_block(cfg, indent='  '):
    jira = cfg.get('jira', {})
    if not jira.get('enabled'):
        return ''
    lines = [f'{indent}atlassian:', f'{indent}  type: http', f"{indent}  url: {jira['mcp_url']}"]
    if jira.get('headers_helper'):
        lines.append(f"{indent}  headersHelper: {jira['headers_helper']}")
    return '\n'.join(lines)


def tokens_for(cfg, role):
    spec = cfg['team'][role]
    jira = cfg.get('jira', {})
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
        'WORKDIR': spec['workdir'],
        'CAO_TOKEN_ENV': dotted(cfg, 'cao.token_env') or 'CAO_AUTH_LOCAL_TOKEN',
        'JIRA_PROJECT': jira.get('project', ''),
        'JIRA_SITE': jira.get('site', ''),
        'JIRA_MCP_BLOCK': jira_mcp_block(cfg),
        'JIRA_TOOL': '  - "@atlassian"' if jira.get('enabled') else '',
        'CONDUCTOR_LABEL': cfg['team']['conductor']['label'],
        'DEVELOPER_LABEL': cfg['team']['developer']['label'],
        'TASK_REVIEWER_LABEL': cfg['team']['task_reviewer']['label'],
        'CODEX_LABEL': cfg['team']['codex_reviewer']['label'],
    }


def render(cfg, template_path, role):
    with open(template_path) as fh:
        text = fh.read()
    values = tokens_for(cfg, role)
    out = re.sub(r'\{\{([A-Z_]+)\}\}', lambda m: values.get(m.group(1), m.group(0)), text)
    left = re.findall(r'\{\{[A-Z_]+\}\}', out)
    if left:
        sys.exit(f'LEFT {sorted(set(left))} in {template_path}')
    return re.sub(r'\n{3,}', '\n\n', out)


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
    g = sub.add_parser('get')
    g.add_argument('key')
    r = sub.add_parser('render')
    r.add_argument('template')
    r.add_argument('out')
    r.add_argument('--role', required=True)
    args = ap.parse_args()
    cfg = load()
    if args.cmd == 'show':
        print(json.dumps(public_view(cfg), indent=2, ensure_ascii=False))
    elif args.cmd == 'get':
        value = dotted(cfg, args.key)
        if value is None:
            sys.exit(f'no such key: {args.key}')
        print(json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value)
    elif args.cmd == 'render':
        if args.role not in cfg['team']:
            sys.exit(f'unknown role {args.role!r}; roles: {sorted(cfg["team"])}')
        text = render(cfg, args.template, args.role)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, 'w') as fh:
            fh.write(text)
        print(f'RENDERED {args.out}')


if __name__ == '__main__':
    main()
