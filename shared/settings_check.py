"""Checks the settings: each against its row in SETTINGS, then some against each other. check_...() gives (errors,
warnings), ..._errors() and ..._warnings() give one of the two. Library only."""
import json
import math
import os
import re
import sys

from shared.settings import (ADDED, AGENTS_WITH_ACCOUNT, BOARD_TABLES, MAY_BE_MISSING, PACA_NAMES, PRICES, RENAMED,
                             SETTINGS, SWITCH, TEAM_NAME, Number, Text, board_on, dotted, settings_from_team_name,
                             toml_name)
from shared.team.roles import Provider, TeamRole


def fits(row, value):
    """Does this row of SETTINGS allow the value?"""
    if isinstance(row, dict):
        return isinstance(value, dict)
    if isinstance(row, list):
        return isinstance(value, list) and all(fits(row[0], item) for item in value)
    if isinstance(row, range):      # for Python true is a number too
        return type(value) is int and value >= row.start and (value < row.stop or row.stop == sys.maxsize)
    if isinstance(row, Number):
        return type(value) in (int, float) and row.lowest <= value < math.inf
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
    if isinstance(row, Number):
        return f'a number from {row.lowest}'
    if isinstance(row, Text):
        return row.words
    *most, last = map(json.dumps, row)      # true, false and texts as TOML writes them
    return f"{', '.join(most)} or {last}" if most else last


def file_of(cfg, path):
    """The name of the file that gives this setting its value, or None when it is in neither. It is known from the
    reading that made `cfg`: settings that no file gave have none."""
    for name, node in getattr(cfg, 'files', {}).items():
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
            if key not in (*MAY_BE_MISSING, *PRICES):
                yield here, f'is missing: it must be {in_words(row)}'
            continue
        if fits(row, value):
            if isinstance(row, dict):
                yield from wrong_settings(cfg, value, row, here)
            if isinstance(row, list) and isinstance(row[0], dict):
                for number, table_in_list in enumerate(value, 1):
                    for inner, what in wrong_settings(cfg, table_in_list, row[0]):
                        yield here, f'number {number}: {toml_name(inner)} {what}'
            continue
        if value == '' and isinstance(row, (Text, range)) and here[0] in BOARD_TABLES and here[1] != 'mcp':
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


def errors_and_empty(cfg, *tables):
    """(errors, the names of what is not filled in yet) of these tables. No line repeats a value, except a word that is
    not in an enum: a key pasted into the wrong setting must not be printed."""
    found = [(path, what) for path, what in wrong_settings(cfg, cfg)
             if path[0] in tables and (path[:2] != ('paca', 'mcp') or board_on(cfg) or not has_row(path))]
    return ([error_line(cfg, path, what) for path, what in found if what],
            [toml_name(path[1:]) for path, what in found if not what])


def why_no_approver(cfg, login):
    """Why this login cannot approve a pull request, or ''."""
    if login.lower() == cfg['owner_login'].lower():
        return 'is owner_login, the pull request author; GitHub does not let an author approve'
    if login.lower() == cfg['github_app']['bot_login'].lower() or login.endswith('[bot]'):
        return 'is a bot, not a person'
    return ''


def approver_errors(cfg):
    """Errors of merge_policy.approvers."""
    return [f'merge_policy.approvers: {login} {why}' for login in cfg['merge_policy']['approvers']
            if (why := why_no_approver(cfg, login))]


# Reasoning effort per provider. Claude Code passes it as `--effort` (from the profile's
# claudeConfig.effort); Codex as `-c model_reasoning_effort=` (from codexConfig). No `effort` in a
# role, or an empty one: the model's own default. Codex checks a level against the model itself.
CLAUDE_EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')


def effort_errors(cfg):
    agents = {role: cfg['team'][role] for role in TeamRole}
    return [error_line(cfg, ('team', agent, 'effort'), f'must be {in_words(CLAUDE_EFFORTS)} for Claude Code, or empty')
            for agent, spec in agents.items()
            if spec['provider'] == Provider.CLAUDE_CODE and spec.get('effort') and spec['effort'] not in CLAUDE_EFFORTS]


def empty_setting_warnings(cfg):
    """Warnings of two settings that may stay empty, and what is missing then."""
    warnings = []
    if not dotted(cfg, 'merge_policy.approvers'):
        warnings.append('merge_policy.approvers is empty: a pull request over max_changed_lines stops '
                        'with ESCALATE_SIZE, and nobody can release it')
    if not dotted(cfg, f'clones.{TeamRole.CONDUCTOR}'):
        warnings.append(f'clones.{TeamRole.CONDUCTOR} is empty: the conductor reads the code there before it writes '
                        "a task's approach")
    return warnings


def follows_from_another_name(name, value, team_name):
    """Is this value of the setting `name` what the name of another team gives it? Each word in it can be that name."""
    text = str(value).rstrip('/')
    if name == 'cao.session':
        text = text.removeprefix('cao-')        # commands/team.py takes a session with it too
    clones_folder = os.path.dirname(os.path.dirname(text))
    others = [word for word in re.findall('[a-z0-9]+', text) if word != team_name and fits(TEAM_NAME, word)]
    return any(text == str(settings_from_team_name(other, clones_folder)[name]) for other in others)


def another_teams_name_warnings(cfg, board):
    """A warning that names the settings with the name of another team in them: with a right `team.name` only a person
    can have set them so."""
    team_name = dotted(cfg, 'team.name')
    if not fits(TEAM_NAME, team_name):
        return []
    names = [name for name in settings_from_team_name(team_name, '') if board or name.split('.')[0] not in BOARD_TABLES]
    if found := [name for name in names if follows_from_another_name(name, dotted(cfg, name), team_name)]:
        return [f"{', '.join(found)}: set by hand to what another team.name gives. Two teams on one machine can get in "
                "each other's way then; an empty one follows from team.name"]
    return []


def check_paca(cfg):
    """(errors, warnings) of `paca`."""
    errors, empty = errors_and_empty(cfg, 'paca')
    for group, keys in PACA_NAMES.items():
        users = {}
        for key in keys:
            if value := dotted(cfg, f'paca.{group}.{key}'):
                users.setdefault(str(value), []).append(key)
        errors += [f"paca.{group}: {', '.join(same)} must differ from each other"
                   for same in users.values() if len(same) > 1]
    return errors, [f"paca is unfinished, empty: {', '.join(empty)}"] if empty else []


def account_errors(cfg):
    """Errors of `paca.accounts`, the accounts behind paca.members. Only the policies name them, so an empty one
    matters to write_policies() alone."""
    ids = {agent: dotted(cfg, f'paca.accounts.{agent}') for agent in AGENTS_WITH_ACCOUNT}
    used = [*ids.values(), *(dotted(cfg, f'paca.members.{agent}') for agent in PACA_NAMES['members'])]
    return [error_line(cfg, ('paca', 'accounts', agent),
                       "must be an account's id that is there once: it is not the account's id as a member")
            for agent, value in ids.items() if value and used.count(value) > 1]


def check_receiver(cfg):
    """(errors, warnings) of `paca_receiver`, the settings of services/paca_receiver/."""
    errors, empty = errors_and_empty(cfg, 'paca_receiver')
    if dotted(cfg, 'paca_receiver.address') == '0.0.0.0' \
            and dotted(cfg, 'paca_receiver.listen_on_every_interface') is False:
        errors.append(error_line(cfg, ('paca_receiver', 'address'), 'means every interface of this machine: name one, '
                                 'or set paca_receiver.listen_on_every_interface to true'))
    return errors, [f"paca_receiver is unfinished, empty: {', '.join(empty)}"] if empty else []


def check_board(cfg):
    """(errors, warnings) of the tables that only the board needs."""
    paca_errors, paca_warnings = check_paca(cfg)
    receiver_errors, receiver_warnings = check_receiver(cfg)
    return paca_errors + receiver_errors + account_errors(cfg), paca_warnings + receiver_warnings


def unknown_board_errors(cfg):
    """Errors of the board's tables with the board off: a name that has no row is wrong then too."""
    return [error_line(cfg, path, what) for path, what in wrong_settings(cfg, cfg)
            if path[0] in BOARD_TABLES and not has_row(path)]


def effort_variable_warnings():
    """A warning when the shell has a variable that wins over team.<role>.effort."""
    if not os.environ.get('CLAUDE_CODE_EFFORT_LEVEL'):
        return []
    return ['CLAUDE_CODE_EFFORT_LEVEL is set here: in an agent it wins over the effort in team.<role>.effort']


def old_file_warnings(cfg):
    """Warnings of the JSON files of an older kit that are still there."""
    return [f'{name} is left over: only the TOML files are read. Delete it when they have all that you need'
            for name in ('workplace.json', 'workplace.local.json') if os.path.exists(os.path.join(cfg['kit'], name))]


def check_settings(cfg, board=True):
    """(errors, warnings): settings that would make the loop do the wrong thing, and settings
    that are merely unfinished; without `board`, not those that only the board needs. Nothing is read from Paca
    or GitHub."""
    errors, _ = errors_and_empty(cfg, *(key for key in {**SETTINGS, **cfg} if key not in BOARD_TABLES))
    if not errors:      # settings are compared with each other only when each is right by itself
        errors = approver_errors(cfg) + effort_errors(cfg)
    if board or not fits(SWITCH, dotted(cfg, 'paca.enabled')):      # the switch itself is in `paca`
        board_errors, board_warnings = check_board(cfg)
    else:
        board_errors, board_warnings = unknown_board_errors(cfg), []
    return errors + board_errors, (empty_setting_warnings(cfg) + another_teams_name_warnings(cfg, board)
                                   + board_warnings + effort_variable_warnings())


def require_valid(cfg, board=True):
    """Stop before any work starts on settings that contradict each other."""
    errors, _ = check_settings(cfg, board)
    if errors:
        sys.exit('configuration_error:\n' + '\n'.join(f'- {e}' for e in errors))
