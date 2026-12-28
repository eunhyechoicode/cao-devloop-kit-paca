#!/usr/bin/env python3
"""One place for this install's values: workplace.toml deep-merged with workplace.local.toml.

  devloop workplace show                 print the merged, non-secret values
  devloop workplace get <dotted.key>     print one value (JSON for objects)
  devloop workplace link <KEY>           print the address that opens a Story, draft or task in Paca
  devloop workplace check                report settings that are wrong, unfinished or from an
                                         older kit; exit 1 on any ERROR
  devloop workplace render <tmpl> <out> --role <role>
                                         fill the blanks of a profile template, such as {{MODEL}}, for
                                         one team role
  devloop workplace policies             fill the policies of the kit's Paca roles with the ids of paca.accounts,
                                         into state/paca-policies (see setup/paca_policies/README.md)
  devloop workplace convert              bring the settings of an older kit over, between two Stories: write
                                         workplace.local.toml from its workplace.local.json, or give the agents and
                                         their profiles the new names in it, and the agents in state/team.json. The old
                                         file stays, with .old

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
import tempfile
import tomllib

from shared.kit_folder import KIT_FOLDER
from shared.settings import (ACCOUNTS, NO_TOML_FILES, OLD_REFERENCE, PACA_NAMES, _merge, board_on, dotted, load,
                             old_names, problems, require_valid, task_link, toml_name, with_new_names)
from shared.story.records import open_stories
from shared.team.record import read_team, team_file
from shared.team.roles import OLD_NAMES, OLD_PROFILES, Job, Lane, Provider, TeamRole, lane_role


def effort_block(spec, indent=''):
    """The profile lines that set a role's reasoning effort, or '' when the role sets none."""
    level = spec.get('effort')
    if not level:
        return ''
    if spec.get('provider') == Provider.CODEX:
        return f'{indent}codexConfig:\n{indent}  model_reasoning_effort: "{level}"'
    return f'{indent}claudeConfig:\n{indent}  effort: "{level}"'


def team_table(cfg):
    """The team as Markdown table rows: role, model, effort."""
    return '\n'.join(f"| `{role}` | {spec['label']} | {spec.get('effort') or 'model default'} |"
                     for role, spec in cfg['team'].items())


def paca_values(cfg):
    """The values for the blanks {{PACA_TOOLS}} and {{PACA_MCP_BLOCK}} in the conductor's profile template: the tools
    for the board and the MCP server that has them, as lines of the profile. Both are '' with the board off."""
    if not board_on(cfg):
        return {'PACA_TOOLS': '', 'PACA_MCP_BLOCK': ''}
    from commands.paca_mcp import TOOLS   # needed only with the board on
    return {'PACA_TOOLS': '\n'.join(f'  - "@paca/{tool}"' for tool in TOOLS),
            'PACA_MCP_BLOCK': f"  paca:\n    type: stdio\n    command: {cfg['kit']}/bin/devloop\n    args: [paca_mcp]"}


def policy_values(cfg):
    """The values for the blanks in setup/paca_policies/*.tmpl, such as {{PACA_PROJECT}}: the project's id and lists of
    accounts. A list of accounts has the quotes and commas but no brackets, such as "id-1", "id-2", because the template
    has the brackets: [{{TEAM_ACCOUNTS}}]."""
    ids = {role: dotted(cfg, f'paca.accounts.{role}') for role in ACCOUNTS}

    def accounts(*roles):
        return ', '.join(f'"{ids[role]}"' for role in roles if ids[role])
    return {'PACA_PROJECT': dotted(cfg, 'paca.project_id', ''),
            'CONDUCTOR_ACCOUNT': accounts(TeamRole.CONDUCTOR),
            'TEAM_ACCOUNTS': accounts(*PACA_NAMES['members']),
            'DRAFT_ACCOUNTS': accounts(TeamRole.CONDUCTOR, 'analyst'),
            'OTHER_ACCOUNTS': accounts(*ACCOUNTS[1:])}


def values_for(cfg, role):
    """The values for all blanks that a profile template or a policy may have, by the blank's name. `role` is the agent
    whose profile is filled."""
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
        **paca_values(cfg),
        **policy_values(cfg),
        'LANE': lane_of(role),
        'EFFORT': spec.get('effort') or 'model default',
        'TEAM_TABLE': team_table(cfg),
    }


def template_path(cfg, role):
    """The profile template of a role. It has the name of the agent that does the same job in the normal lane."""
    return os.path.join(cfg['kit'], 'agents', 'profiles', f"{role.removesuffix(f'-{Lane.HARD}')}.md.tmpl")


def render(cfg, template_path, role):
    with open(template_path) as fh:
        text = fh.read()
    values = values_for(cfg, role)
    # A blank alone on its line that has no value (EFFORT_BLOCK of a role without an effort, for
    # example) takes its line with it.
    text = re.sub(r'^\{\{([A-Z_]+)\}\}\n', lambda m: '' if values.get(m.group(1)) == '' else m.group(0),
                  text, flags=re.M)
    out = re.sub(r'\{\{([A-Z_]+)\}\}', lambda m: values.get(m.group(1), m.group(0)), text)
    left = re.findall(r'\{\{[A-Z_]+\}\}', out)
    if left:
        sys.exit(f'LEFT {sorted(set(left))} in {template_path}')
    return re.sub(r'\n{3,}', '\n\n', out)


def lane_of(role):
    return Lane.HARD if role in [lane_role(job, Lane.HARD) for job in Job] else Lane.NORMAL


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


def by_path(settings, table=()):
    """{the keys that lead to it: value} of all settings; a table is among them only when it is empty."""
    out = {}
    for key, value in settings.items():
        path = (*table, key)
        out.update(by_path(value, path) if isinstance(value, dict) and value else {path: value})
    return out


def toml_text(settings, example=''):
    """`settings` as TOML. What `example`, a TOML file of this kit, has too comes in its order and with its comments,
    the rest after it. ValueError names the keys with a value of a kind that no setting has, such as null."""
    values = by_path(settings)
    if other := [toml_name(path) for path, value in values.items() if not (
            isinstance(value, (str, int, float)) or value == {}
            or isinstance(value, list) and all(isinstance(item, str) for item in value))]:
        raise ValueError(', '.join(other))
    tables = {}
    for path, value in values.items():
        if value == {}:
            tables[path] = {}
        else:
            tables.setdefault(path[:-1], {})[path[-1]] = value
    comments, above, table = {}, [], ()     # {path of a table or a setting: (the lines above it, the words beside it)}
    for line in example.splitlines():
        if line.startswith('#'):
            above.append(line)
            continue
        if line.startswith('['):
            table = tuple(line[1:-1].split('.'))
            comments[table] = above, ''
        elif line:
            comments[*table, line.partition(' = ')[0]] = above, line.partition('  # ')[2]
        above = []
    order = list(comments)

    def place(path):
        return order.index(path) if path in comments else len(order)

    lines = []
    for table in sorted(tables, key=lambda table: (table != (), place(table))):     # first what is in no table
        if table:
            lines += ['', *comments.get(table, ([], ''))[0], f'[{toml_name(table)}]']
        for key in sorted(tables[table], key=lambda key: place((*table, key))):
            above, beside = comments.get((*table, key), ([], ''))
            # TOML writes these values as JSON does.
            line = f'{toml_name([key])} = {json.dumps(tables[table][key], ensure_ascii=False)}'
            if beside and len(f'{line}  # {beside}') > 120:
                above, beside = [*above, f'# {beside}'], ''
            lines += [*above, f'{line}  # {beside}' if beside else line]
    return '\n'.join(lines).lstrip('\n') + '\n'


NO_EFFORT = 'For a role that is to have no effort, where workplace.toml has one, write "effort": ""'

# What only one of the two shared files has: the settings that came after the last workplace.json, and those that went.
# They are no change by a person, so convert() does not stop at them. A later new setting is added here.
NOT_COMPARED = ('limits.hard_lane_after_fixes', 'paca_receiver.read_error_limit', 'paca_receiver.name', 'watch.name',
                'paca.version', *(f'team.{role}.template' for role in TeamRole))


def write_local(kit, text):
    """Write workplace.local.toml, for its owner alone, in one step."""
    file, tmp = tempfile.mkstemp(prefix='workplace.local.toml.', dir=kit)       # a new one, never a file that is there
    try:
        with open(file, 'w') as fh:
            os.fchmod(file, 0o600)
            fh.write(text)
        os.replace(tmp, os.path.join(kit, 'workplace.local.toml'))
    except BaseException:
        os.unlink(tmp)
        raise


def rename_in_team_file(cfg):
    """Give each agent its new name in state/team.json: the agents and devloop-pr-watch look up a terminal there by the
    role."""
    if team := read_team(cfg):
        team['roles'] = {OLD_NAMES.get(role, role): agent for role, agent in team['roles'].items()}
        with open(team_file(cfg), 'w') as fh:       # as save_team() does, so the file keeps its mode
            json.dump(team, fh, indent=2)


def old_name_in(line, table):
    """The pattern that finds an old name of an agent or of its profile in this line of a TOML table, as the kit's own
    files write it."""
    old = '|'.join(OLD_NAMES)
    if line.lstrip().startswith('['):
        return rf'(?<=\[team\.)({old})(?=\])'
    if table in ('clones', 'paca.members', 'paca.accounts'):
        return rf'(?<![\w-])({old})(?=\s*=)'
    if table.startswith('agent_tools.'):
        return rf'(?<=["\'])({old})(?=["\'])'
    if line.split('=')[0].strip() == 'profile':
        return rf'(?<=["\'])({'|'.join(OLD_PROFILES)})(?=["\'])'
    return OLD_REFERENCE


def text_with_new_names(text):
    """The text of a workplace.local.toml with the new name of each agent and of its profile, all else as it was, the
    comments too. A name that is written in another way stays: rename_agents() notices it."""
    lines, table, new = [], '', {**OLD_NAMES, **OLD_PROFILES}
    for line in text.splitlines(keepends=True):
        setting, mark, comment = line.partition('#')
        if head := re.match(r'\s*\[(.+)\]', setting):
            table = head[1]
        lines.append(re.sub(old_name_in(setting, table), lambda found: new[found[0]], setting) + mark + comment)
    return ''.join(lines)


def rename_agents(kit, cfg):
    """Give each agent its new name in workplace.local.toml and state/team.json, and its profile in the first. It prints
    names of keys, of agents and of profiles, never another value."""
    file = os.path.join(kit, 'workplace.local.toml')
    with open(file, newline='') as fh:
        text = fh.read()
    settings = tomllib.loads(text)
    found = [f'{old} -> {new}' for old, new in old_names(settings)]
    if not found:
        print('ALREADY workplace.local.toml is there and has the names of this kit: nothing was changed')
        return
    refuse_with_open_story(cfg)
    if os.path.lexists(file + '.old'):
        sys.exit('REFUSED workplace.local.toml.old is there already: move it away')
    text = text_with_new_names(text)
    try:
        same = tomllib.loads(text) == with_new_names(settings) and not any(old_names(tomllib.loads(text)))
    except tomllib.TOMLDecodeError:         # the old name and the new one are both there
        same = False
    if not same:
        sys.exit('REFUSED this command does not know how one of these is written, or it is there with both names. '
                 'Change them by hand:\n' + '\n'.join(found))
    rename_in_team_file(cfg)
    os.link(file, file + '.old')            # not renamed: the settings are there at every moment
    write_local(kit, text)
    print('\n'.join(f'RENAMED {line}' for line in found) + '\nKEPT the old file as workplace.local.toml.old')


def refuse_with_open_story(cfg):
    if stories := open_stories(cfg):
        sys.exit(f"REFUSED {', '.join(stories)} is not closed: run this command between two Stories\n"
                 'hint: close it first, with the kit and the settings from before the update')


def convert(kit):
    """Bring the settings of an older kit over: write workplace.local.toml from its workplace.local.json, or give the
    agents their new names in the one that is there. It prints names of keys and never a value: a key pasted into the
    wrong setting must not be printed."""
    cfg = {'state_dir': os.path.join(kit, 'state')}
    new, old, backup, shared, example, old_shared = (os.path.join(kit, f'workplace.{end}') for end in (
        'local.toml', 'local.json', 'local.json.old', 'toml', 'local.example.toml', 'json'))
    if os.path.exists(new):
        return rename_agents(kit, cfg)
    if not (os.path.exists(shared) and os.path.exists(example)):
        sys.exit(NO_TOML_FILES)
    if not os.path.exists(old):
        sys.exit('REFUSED there is no workplace.local.json\n'
                 'hint: copy workplace.local.example.toml to workplace.local.toml and put your own values into it')
    refuse_with_open_story(cfg)
    if os.path.lexists(backup):     # also a link to nothing
        sys.exit('REFUSED workplace.local.json.old is there already: move it away')
    try:
        with open(old) as fh:
            settings = json.load(fh)
    except json.JSONDecodeError as exc:
        sys.exit(f'REFUSED workplace.local.json is not JSON: line {exc.lineno}, column {exc.colno}')
    settings = with_new_names(settings)
    if both := [f'{was} and {name}' for was, name in old_names(settings)]:
        sys.exit(f"REFUSED one agent is there with its old name and its new one, take one out: {', '.join(both)}")
    try:
        with open(example) as fh:
            text = toml_text(settings, fh.read())
    except ValueError as exc:
        sys.exit(f'REFUSED a setting is a text, a number, true, false or a list of texts, never null: {exc}\n'
                 f'hint: take the key out, then the value of workplace.toml counts. {NO_EFFORT}')
    if os.path.exists(old_shared):
        with open(old_shared) as fh, open(shared, 'rb') as toml:
            files = with_new_names(json.load(fh)), tomllib.load(toml)
        # Each value as its JSON text: for Python false is equal to 0, and 1 to 1.0.
        before, now = ({toml_name(path): json.dumps(value) for path, value in by_path(_merge(file, settings)).items()}
                       for file in files)
        if other := [name for name in {**before, **now} if name not in ('_about', *NOT_COMPARED)
                     and before.get(name) != now.get(name)]:
            sys.exit(f"REFUSED workplace.json and workplace.toml differ: {', '.join(other)}\n"
                     'hint: put a value of your own into workplace.local.json, delete workplace.json, convert again; '
                     f'for the others the value of workplace.toml counts then. {NO_EFFORT}')
    try:
        same = tomllib.loads(text) == settings
    except tomllib.TOMLDecodeError:
        same = False
    if not same:
        sys.exit('REFUSED the TOML would not say the same as workplace.local.json: look for unusual characters in it')
    rename_in_team_file(cfg)
    write_local(kit, text)
    os.rename(old, backup)
    print(f"CONVERTED {', '.join(map(toml_name, by_path(settings)))}\nKEPT the old file as workplace.local.json.old")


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
    sub.add_parser('convert')
    args = ap.parse_args()
    if args.cmd == 'convert':       # before load(), which stops when there is only the old file
        return convert(os.environ.get('DEVLOOP_KIT') or str(KIT_FOLDER))
    cfg = load()
    if args.cmd == 'show':
        print(json.dumps(public_view(cfg), indent=2, ensure_ascii=False))
    elif args.cmd == 'check':
        errors, warnings = problems(cfg, board_on(cfg))
        warnings += [f'{name} is left over: only the TOML files are read. Delete it when they have all that you need'
                     for name in ('workplace.json', 'workplace.local.json')
                     if os.path.exists(os.path.join(cfg['kit'], name))]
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
        require_valid(cfg, board_on(cfg))
        if args.role not in cfg['team']:
            sys.exit(f'unknown role {args.role!r}; roles: {sorted(cfg["team"])}')
        text = render(cfg, args.template, args.role)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, 'w') as fh:
            fh.write(text)
        print(f'RENDERED {args.out}')
    elif args.cmd == 'policies':
        write_policies(cfg)
