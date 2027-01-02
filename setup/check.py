#!/usr/bin/env python3
"""Lists everything in which a Paca project, the settings and the receiver's files do not fit, and whether the kit's two
programs run. It only reads.

  devloop check     a line for each thing, then how many; exit status 1 if there is one, else 0

The first word of a line says where to look:
  SETTINGS                the form of `paca` and `paca_receiver`, as shared/settings_check.py checks them
  FILE                    the receiver's certificate, key or one of its secret files, with which it would not start, or
                          the file with the webhook's address, without which no alert goes there
  PACA                    Paca, or a part of the project, cannot be read: nothing is known about that part
  VERSION PREFIX          Paca's release, the project's task prefix
  STATUSES TYPES MEMBERS  a name or a role in the settings that the project does not have; MEMBERS also when the
                          Analyst, paca.accounts.analyst, is no agent of the project or has not just the role Analyst
  CUSTOM_FIELDS           a custom field in the settings that the project does not have, or that is no number field
  WARN                    an agent whose member has another display name in Paca. The ids in the settings decide who an
                          agent is, so the line is not counted and the exit status stays as it is
  PULL_REQUESTS           whether a Story's pull request is linked on the board, or the Story gets a comment with its
                          address instead. Not counted either
  PERMISSIONS             an action that Paca refuses the conductor: on the project, to create tasks, or on a draft of
                          the Analyst, to start it. Not counted when it says that there was no draft to ask about
  PROGRAM                 whether devloop-pr-watch or devloop-paca-receiver runs (shared/program_state.py). Counted only
                          when it is dead or hangs. Without a board or the receiver's settings no line is about the
                          receiver

While paca.accounts.analyst is empty nothing is said of an Analyst, and never of another agent in the project. The
Analyst's role is known by its name only: not what it allows, nor whether the agent has one in the workspace too. Of
the conductor's role Paca is asked just for the actions above, of those of the other six accounts for nothing.
An empty setting has only its SETTINGS line. No line repeats a setting's value: it could be a key in the wrong
place. The project's custom fields are read only when paca.custom_fields names one.

Assumed, because the trial did not show it: how Paca tells its version, a member's roles and account, that a field is
for numbers, and what an account may do (15, 16, 21, 23 and 24 in shared/paca/api.py).
"""
import argparse
import sys
from contextlib import contextmanager

from shared.alerts import webhook_address
from shared.paca.api import MemberType, Paca, PacaError
from shared.paca.git_integration import linked_repository_id
from shared.paca.roles import wrong_roles
from shared.paca.statuses import BoardStatus
from shared.paca.story_numbers import why_no_number_field
from shared.program_state import ProgramState, program_lines
from services.paca_receiver.request_handler import tls_context
from services.paca_receiver.signed_request import read_secret
from shared.settings import PACA_NAMES, PACA_VERSION, SETTINGS, board_on, dotted, load
from shared.settings_check import check_paca, check_receiver, fits
from shared.team.roles import TeamRole, agent_name

ON_THE_PROJECT = 'the project, so the conductor cannot create tasks'
ON_A_DRAFT = 'a draft of the Analyst, so a draft cannot be started'
POLICY_AGAIN = 'run `bin/devloop workplace policies` and put the policy into Paca again'


def text_settings(cfg, path):
    """The settings under `path` that are a text and not empty. The others are for the settings check to report."""
    group = dotted(cfg, path)
    return {k: v for k, v in group.items() if v and isinstance(v, str)} if isinstance(group, dict) else {}


def reason_without_path(exc, path):
    """Why the file at `path` is of no use, without the path: a secret in the wrong place may look like one."""
    text = getattr(exc, 'strerror', None) or str(exc)   # the text of an OSError has the path in another spelling
    return text.replace(path, 'the file') if path else text


def check_files(receiver):
    lines, readable_tls_files = [], []
    for name in [name for name in ('cert_file', 'key_file', 'secret_file', 'start_secret_file') if name in receiver]:
        try:
            if name.endswith('secret_file'):
                read_secret(receiver, name)
            else:
                with open(receiver[name], 'rb') as fh:
                    if not fh.read().strip():
                        raise OSError(f'{receiver[name]} is empty')
                readable_tls_files.append(name)
        except (OSError, PacaError) as exc:
            lines.append(f"FILE paca_receiver.{name}: {reason_without_path(exc, receiver[name])}")
    if len(readable_tls_files) == 2:
        try:
            tls_context(receiver)
        except OSError as exc:
            lines.append(f'FILE {exc}')
    return lines


def check_webhook_file(cfg):
    if 'notify_webhook_file' not in text_settings(cfg, 'watch'):
        return []
    try:
        webhook_address(cfg)
    except OSError as exc:
        return [f'FILE watch.notify_webhook_file: {exc}']
    return []


def where_pull_requests_are_shown(paca, repo):
    instead = 'a Story gets a comment with the address of its pull request, and no link'
    try:
        repository_id = linked_repository_id(paca, repo)
    except PacaError as exc:
        if exc.status == 403:
            return f"PULL_REQUESTS the conductor's role in Paca lacks git:read: {instead}"
        return f'PULL_REQUESTS Paca does not tell whether the repository is linked: {exc}'
    if not repository_id:
        return f'PULL_REQUESTS the repository is not linked in Paca: {instead}'
    return ('PULL_REQUESTS the repository is linked in Paca: a pull request is linked to its Story and to each subtask '
            'of the team')


def find_draft(cfg, paca, from_paca):
    """(the id of a draft of the Analyst that nobody has yet, or None; why there is none to ask about). Without an
    Analyst in the settings there is nothing to say: both are empty."""
    account = text_settings(cfg, 'paca.accounts').get('analyst')
    if not account:
        return None, ''
    analyst = next((m for m in from_paca.get('members', [])
                    if m['account'] == account and m['kind'] == MemberType.AGENT), None)
    status = text_settings(cfg, 'paca.statuses').get(BoardStatus.REFINEMENT)
    task_type = text_settings(cfg, 'paca.types').get('story')
    status_ids = [x['id'] for x in from_paca.get('statuses', []) if x['name'] == status]
    type_ids = [x['id'] for x in from_paca.get('types', []) if x['name'] == task_type]
    if not analyst or len(status_ids) != 1 or len(type_ids) != 1:
        return None, 'the project does not show the Analyst, the status Refinement or the type Story of the settings'
    drafts = paca.unassigned_task_ids(status_ids[0], analyst['id'], type_ids[0])
    return (drafts[0], '') if drafts else (None, 'the Analyst has no draft in Refinement that is assigned to nobody')


def refused_permissions(paca, draft_id):
    """A line for each action that Paca refuses the conductor, on the project and on this draft unless it is None."""
    checks = [('tasks:write', None)] + ([('tasks:write', draft_id), ('tasks:comment', draft_id)] if draft_id else [])
    refused = [check for check, is_allowed in zip(checks, paca.are_allowed(checks)) if not is_allowed]
    return [f"PERMISSIONS the conductor's role in Paca does not allow {action} on "
            f"{ON_A_DRAFT if task_id else ON_THE_PROJECT}: {POLICY_AGAIN}" for action, task_id in refused]


@contextmanager
def unread_part_as_line(part, lines):
    """A 403 or 404 is about this part only: it adds a line to `lines`, and the next part comes."""
    try:
        yield
    except PacaError as exc:
        if exc.status not in (403, 404):
            raise
        lines.append(f'PACA the {part} cannot be read: {exc}')


def read_from_paca(cfg):
    """({part: what Paca has}, the lines for what it does not tell or refuses the conductor, the lines that do not
    count). A 403 or 404 is about one part; after any other error nothing more is asked."""
    paca, from_paca, lines, uncounted = text_settings(cfg, 'paca'), {}, [], []
    connection = {name: paca.get(name, '') for name in ('url', 'project_id', 'key_file')}
    try:
        if not all(value == '' or fits(SETTINGS['paca'][name], value) for name, value in connection.items()):
            raise PacaError(0, 'the settings for its address, project or key file are wrong')
        client = Paca({'paca': dict(connection, task_prefix='not used here')})
        fields = ['fields'] if text_settings(cfg, 'paca.custom_fields') else []
        for part in ('version', 'prefix', *PACA_NAMES, *fields):
            with unread_part_as_line(part, lines):
                from_paca[part] = getattr(client, part)()
        if board_on(cfg):
            uncounted.append(where_pull_requests_are_shown(client, cfg['repo']))
            draft_id = None
            with unread_part_as_line('drafts of the Analyst', lines):
                draft_id, why_no_draft = find_draft(cfg, client, from_paca)
                if why_no_draft:
                    uncounted.append(f'PERMISSIONS the start of a draft was not checked: {why_no_draft}')
            with unread_part_as_line('permissions', lines):
                lines += refused_permissions(client, draft_id)
    except PacaError as exc:
        what = 'refuses the key' if exc.status == 401 else 'cannot be read'
        lines.append(f"PACA {what}, so nothing more is compared: {reason_without_path(exc, connection['key_file'])}")
    return from_paca, lines, uncounted


def wrong_analyst(account, members):
    """A line when `account`, paca.accounts.analyst, is no agent among `members` or has not just the role Analyst."""
    member = next((m for m in members if m['account'] == account), None)
    if not member or member['kind'] != 'agent':
        return ['paca.accounts.analyst has to be the account of an agent in the project; it is '
                + (f"of the kind {member['kind']}" if member else 'no member of it')]
    if member['roles'] != ['Analyst']:
        return ["paca.accounts.analyst has to have Paca's role Analyst and no other; it has: "
                f"{', '.join(member['roles']) or 'none'}. On the Team page give it that one, take the others away"]
    return []


def wrong_custom_fields(wanted, fields):
    """A line for each of `wanted`, {number of a Story: field key}, that is no number field among `fields`."""
    return [f'CUSTOM_FIELDS paca.custom_fields.{number}: {why}' for number, key in wanted.items()
            if (why := why_no_number_field(key, fields))]


def compare_with_settings(cfg, from_paca):
    """A line for each thing that Paca has otherwise than the settings. `from_paca` is as read_from_paca() gives it."""
    lines, prefix = [], text_settings(cfg, 'paca').get('task_prefix')
    if from_paca.get('version', PACA_VERSION) != PACA_VERSION:
        lines.append(f"VERSION this Paca is {from_paca['version']!r}, the supported release is {PACA_VERSION}")
    if prefix and from_paca.get('prefix', prefix) != prefix:
        lines.append(f"PREFIX paca.task_prefix is another than the project's, {from_paca['prefix']!r}")
    for group in [name for name in PACA_NAMES if name in from_paca]:
        wanted = text_settings(cfg, f'paca.{group}')
        if group == 'members':
            analyst = text_settings(cfg, 'paca.accounts').get('analyst')
            lines += [f'MEMBERS {line}' for line in wrong_roles(wanted, from_paca[group])
                      + (wrong_analyst(analyst, from_paca[group]) if analyst else [])]
            continue
        names = [x['name'] for x in from_paca[group]]
        lines += [f"{group.upper()} paca.{group}.{key}: the project has {names.count(name) or 'none'} of this name; "
                  f"it has: {', '.join(names)}" for key, name in wanted.items() if names.count(name) != 1]
    if 'fields' in from_paca:
        lines += wrong_custom_fields(text_settings(cfg, 'paca.custom_fields'), from_paca['fields'])
    return lines


def other_display_names(cfg, members):
    """A line for each agent whose member, one of the project's `members`, has another display name than the agent."""
    ids, names = text_settings(cfg, 'paca.members'), {m['id']: m['name'] for m in members}
    wanted = {role: agent_name(cfg['team']['name'], role) for role in TeamRole}
    return [f"WARN paca.members.{role}: the agent's name is {name!r}, its display name in Paca is {names[ids[role]]!r}"
            for role, name in wanted.items() if names.get(ids.get(role), name) != name]


def check(cfg):
    """(the lines for what does not fit, the lines that do not count)."""
    settings_lines = [f'SETTINGS {line}' for errors, warnings in (check_paca(cfg), check_receiver(cfg))
                      for line in errors + warnings]
    from_paca, unread_lines, uncounted = read_from_paca(cfg)
    lines = (settings_lines + check_files(text_settings(cfg, 'paca_receiver')) + check_webhook_file(cfg) + unread_lines
             + compare_with_settings(cfg, from_paca))
    if board_on(cfg):
        uncounted = other_display_names(cfg, from_paca.get('members', [])) + uncounted
    for program_state, line in program_lines(cfg):
        (lines if program_state in (ProgramState.DEAD, ProgramState.HANGS) else uncounted).append(line)
    return lines, uncounted


def main():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    lines, uncounted = check(load())
    for line in lines + uncounted:
        print(' '.join(line.split()))   # an answer that is quoted may have several lines
    print(f'FOUND {len(lines)}' if lines else 'OK nothing found: the settings, the project and the files fit')
    sys.exit(1 if lines else 0)
