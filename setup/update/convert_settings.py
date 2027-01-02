"""Brings the settings of an older kit over, for `devloop workplace convert`: from JSON to TOML, each agent to the new
name, and without the setting `profile`. Library only."""
import json
import os
import re
import sys
import tomllib

from setup.update.toml_text import by_path, toml_text
from shared.paca.story_numbers import StoryNumber
from shared.settings import (NO_TOML_FILES, OLD_REFERENCE, agents_with_profile, deep_merge, dotted, old_names,
                             read_file, toml_name, with_names_from_team_name, with_new_names)
from shared.story.records import refuse_with_open_story
from shared.team.clearing_state import RUNNING_STATES, change_clearing_file, read_clearing_file
from shared.team.record import read_team, team_file
from shared.team.roles import OLD_NAMES, Provider, TeamRole, agent_name
from shared.write_file import write_in_one_step

NO_EFFORT = 'For a role that is to have no effort, where workplace.toml has one, write "effort": ""'

# What only one of the two shared files has: the settings that came after the last workplace.json, and those that went.
# They are no change by a person, so convert() does not stop at them. A later new setting is added here.
NOT_COMPARED = ('limits.hard_lane_after_fixes', 'paca_receiver.read_error_limit', 'paca_receiver.name', 'watch.name',
                'watch.notify_webhook_file', 'model_prices', 'full_test_commands', 'clones_folder', 'paca.time_logging',
                'team.name', 'watch.remind_seconds', 'watch.idle_team_seconds', 'watch.no_progress_seconds',
                *(f'paca.custom_fields.{number}' for number in StoryNumber),
                *(f'conversation_folders.{provider}' for provider in Provider), 'paca.version',
                *(f'team.{role}.{name}' for role in TeamRole for name in ('template', 'profile')))


def rename_in_team_file(cfg):
    """Give each agent its new name in state/team.json: the agents and devloop-pr-watch look up a terminal there by the
    role."""
    if record := read_team(cfg):
        record['roles'] = {OLD_NAMES.get(name, name): agent for name, agent in record['roles'].items()}
        with open(team_file(cfg), 'w') as fh:       # so it keeps its mode; the programs are stopped
            json.dump(record, fh, indent=2)


def refuse_before_or_in_a_story(cfg):
    """Ends the command while a Story is open, or while the sessions are cleared for the next one."""
    refuse_with_open_story(cfg)
    clearing = read_clearing_file(cfg).get('clearing', {})
    if clearing.get('state') in RUNNING_STATES:
        sys.exit(f"REFUSED the clearing before {clearing['story']} is not over: run this command between two Stories\n"
                 'hint: let that Story start and close it first, with the kit and the settings from before the update')


def with_new_roles(clearing):
    """This clearing with the new name of each role. A skipped one has no `sessions`, and only a failed one a `role`."""
    renamed = dict(clearing)
    if 'sessions' in clearing:
        renamed['sessions'] = {OLD_NAMES.get(role, role): session for role, session in clearing['sessions'].items()}
    if 'role' in clearing:
        renamed['role'] = OLD_NAMES.get(clearing['role'], clearing['role'])
    return renamed


def rename_in_clearing_file(cfg):
    """Give each role its new name in state/clearing.json. Was there an old one? If not, nothing is written."""
    clearing = read_clearing_file(cfg).get('clearing', {})
    if with_new_roles(clearing) == clearing:
        return False
    with change_clearing_file(cfg) as clearing_file:
        clearing_file['clearing'] = with_new_roles(clearing_file['clearing'])
    return True


def old_name_in(line, table):
    """The pattern that finds an old name of an agent in this line of a TOML table, as the kit's own files write it."""
    old = '|'.join(OLD_NAMES)
    if line.lstrip().startswith('['):
        return rf'(?<=\[team\.)({old})(?=\])'
    if table in ('clones', 'paca.members', 'paca.accounts'):
        return rf'(?<![\w-])({old})(?=\s*=)'
    if table.startswith('agent_tools.'):
        return rf'(?<=["\'])({old})(?=["\'])'
    return OLD_REFERENCE


def text_with_new_names(text):
    """The text of a workplace.local.toml with the new name of each agent and without the lines of its `profile`, all
    else as it was, the comments too. What is written in another way stays: rename_agents() notices it."""
    lines, table = [], ''
    tables_with_profile = [f'team.{agent}' for agent in agents_with_profile(tomllib.loads(text))]
    for line in text.splitlines(keepends=True):
        setting, mark, comment = line.partition('#')
        if head := re.match(r'\s*\[(.+)\]', setting):
            table = head[1]
        if table in tables_with_profile and setting.split('=')[0].strip() == 'profile':
            continue
        lines.append(re.sub(old_name_in(setting, table), lambda found: OLD_NAMES[found[0]], setting) + mark + comment)
    return ''.join(lines)


def remove_profiles(settings, kit):
    """Take each `profile` out of these settings. Returns a line for each; it says which name the agent will have in CAO
    when that is another one. The value that stood there is never in it."""
    merged, lines = deep_merge(read_file(kit, 'workplace.toml'), settings), []
    for agent in agents_with_profile(settings):
        name = agent_name(merged['team']['name'], OLD_NAMES.get(agent, agent))
        is_new = settings['team'][agent].pop('profile') != name
        lines.append(f'team.{agent}.profile -> nothing in its place'
                     + (f"; the agent's name in CAO will be {name}" if is_new else ''))
    return lines


def rename_agents(kit, cfg):
    """Give each agent its new name in workplace.local.toml, state/team.json and state/clearing.json, and take its
    `profile` out of the first. It prints names of keys and of agents, never another value."""
    file = os.path.join(kit, 'workplace.local.toml')
    with open(file, newline='') as fh:
        text = fh.read()
    settings = tomllib.loads(text)
    renamed, removed = [f'{old} -> {new}' for old, new in old_names(settings)], remove_profiles(settings, kit)
    refuse_before_or_in_a_story(cfg)
    if not renamed and not removed:
        print('RENAMED the roles in state/clearing.json; workplace.local.toml has the names of this kit already'
              if rename_in_clearing_file(cfg) else
              'ALREADY workplace.local.toml is there and has the names of this kit: nothing was changed')
        return
    if os.path.lexists(file + '.old'):
        sys.exit('REFUSED workplace.local.toml.old is there already: move it away')
    text = text_with_new_names(text)
    try:
        same = tomllib.loads(text) == with_new_names(settings) and not any(old_names(tomllib.loads(text)))
    except tomllib.TOMLDecodeError:         # the old name and the new one are both there
        same = False
    if not same:
        sys.exit('REFUSED this command does not know how one of these is written, or it is there with both names. '
                 'Change them by hand:\n' + '\n'.join(renamed + removed))
    rename_in_team_file(cfg)
    rename_in_clearing_file(cfg)
    os.link(file, file + '.old')            # not renamed: the settings are there at every moment
    write_in_one_step(file, text, 0o600)
    print(*(f'RENAMED {line}' for line in renamed), *(f'REMOVED {line}' for line in removed),
          'KEPT the old file as workplace.local.toml.old', sep='\n')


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
    refuse_before_or_in_a_story(cfg)
    if os.path.lexists(backup):     # also a link to nothing
        sys.exit('REFUSED workplace.local.json.old is there already: move it away')
    try:
        with open(old) as fh:
            settings = json.load(fh)
    except json.JSONDecodeError as exc:
        sys.exit(f'REFUSED workplace.local.json is not JSON: line {exc.lineno}, column {exc.colno}')
    removed = remove_profiles(settings, kit)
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
            old_file, new_file = with_new_names(json.load(fh)), tomllib.load(toml)
        if dotted(old_file, 'team.name') is None:       # so what is empty gets the same name on both sides
            old_file = deep_merge(old_file, {'team': {'name': dotted(new_file, 'team.name')}})
        # Each value as its JSON text: for Python false is equal to 0, and 1 to 1.0. What is left to the team's name
        # counts with the value that it gets.
        before, now = ({toml_name(path): json.dumps(value) for path, value in by_path(
            with_names_from_team_name(deep_merge(file, settings))).items()} for file in (old_file, new_file))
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
    rename_in_clearing_file(cfg)
    write_in_one_step(new, text, 0o600)
    os.rename(old, backup)
    print(f"CONVERTED {', '.join(map(toml_name, by_path(settings)))}", *(f'REMOVED {line}' for line in removed),
          'KEPT the old file as workplace.local.json.old', sep='\n')
