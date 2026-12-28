#!/usr/bin/env python3
"""Paca's own MCP server for the conductor, held to the kit's rules. The conductor's profile starts this script; it
starts the server as its child and passes the messages between the two, one JSON object a line.

It shows only TOOLS, refuses a call of any other tool, and refuses a call that FORMS does not allow. A refusal is a
tool error that says what is wrong; the server does not hear of it. The server gets the key of paca.key_file in its
environment, with the address and the project from the settings; of this script's own environment it gets only PASSED.
In all that this script passes on or prints, the key is replaced by <key>.

The ids of the words in FORMS are read from the board for each call that needs them, and kept for no other. While that
fails, such a call is refused and every other one works.

It stops mistakes, not intent: the conductor also has a shell, and can read the key file.

Assumed, read in the source of Paca v0.24.0 and of CAO 2.6.0 and not tried:
- The server is the npm package @paca-ai/paca-mcp, with the release's number as its version. `npx -y` starts it over
  stdio. It takes PACA_API_KEY, PACA_API_URL (it adds /api/v1 itself) and PACA_PROJECT_ID, and refuses a call for
  another project.
- Its tools have the names in TOOLS and the fields in FORMS. update_task sends status and assignee in one request,
  which Paca stores in one transaction; the assignee then replaces all others.
- CAO enforces no list of tools for this server: for Claude Code it passes on nothing of the "@paca/..." entries in
  the profile's allowedTools. They only tell a reader what this script lets through.
- At its start the server loads the MCP module of every enabled plugin from the Paca server and runs it in its own
  process, with the key in reach. This script cannot stop that. It hides such a plugin's tools, but knows tools only by
  name: a plugin's tool with the name of one in TOOLS would pass.
- The pinned version fixes the package and not its dependencies, and npx may download them at the first start. The
  variables in PASSED are enough for that and for the server.
"""
import functools
import json
import os
import signal
import subprocess
import sys
import threading

from shared.paca.api import Paca, PacaError
from shared.paca.key import read_key
from shared.paca.statuses import BoardStatus
from shared.team.roles import TeamRole
from shared.settings import board_on, load, require_valid

PASSED = ('PATH', 'HOME', 'TMPDIR', 'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'http_proxy', 'https_proxy', 'no_proxy',
          'NODE_EXTRA_CA_CERTS')
LAST_ERRORS_SECONDS = 5     # for the last lines of errors of a server that has ended

TOOLS = ('list_tasks', 'get_task', 'get_task_by_number', 'search_tasks', 'list_task_links', 'list_task_activities',
         'list_docs', 'read_doc', 'search_docs', 'list_task_statuses', 'list_task_types', 'list_project_members',
         'create_task', 'update_task', 'create_task_link', 'add_task_comment', 'write_doc')
# A tool that is not free in what it sets -> the forms of a call, one of which it has to have: {field: what it may be},
# with () for anything. A field with a ? may be left out, any other has to be there, and none may be added, but for
# projectId. In a field ...Id the words stand for ids on the board (board_ids), elsewhere for themselves. What a form
# limits has no ?, because Paca fills in what is missing.
FORMS = {
    'create_task': (
        # a draft, or a subtask for the team
        {'title': (), 'description?': (), 'typeId?': (), 'parentTaskId?': (),
         'statusId': (BoardStatus.TODO, BoardStatus.REFINEMENT)},
        # a Story that the conductor starts
        {'title': (), 'description?': (), 'typeId': ('story',), 'parentTaskId?': (),
         'statusId': (BoardStatus.TODO,), 'assigneeId': (TeamRole.CONDUCTOR,)},
        # a person's subtask
        {'title': (), 'description?': (), 'typeId?': (), 'parentTaskId': (),
         'statusId': (BoardStatus.TODO,), 'assigneeId': ('person',)}),
    'update_task': (
        {'taskId': (), 'description': ()},
        # a draft that the user approved
        {'taskId': (), 'statusId': (BoardStatus.TODO,), 'assigneeId': (TeamRole.CONDUCTOR,)}),
    'create_task_link': ({'taskId': (), 'targetTaskId': (), 'linkType': ('blocks', 'relates_to')},),
}


def board_ids(cfg):
    """{a word of FORMS: the ids it stands for}, as the board has them now."""
    paca, conf = Paca(cfg), cfg['paca']
    statuses, members = paca.statuses(), paca.members()
    return {**{board_status: paca._ids('status', statuses, [conf['statuses'][board_status]])
               for board_status in (BoardStatus.TODO, BoardStatus.REFINEMENT)},
            'story': paca._ids('type', paca.types(), [conf['types']['story']]),
            TeamRole.CONDUCTOR: paca._ids('member', members, [conf['members'][TeamRole.CONDUCTOR]], by='id'),
            'person': [m['id'] for m in members if m['kind'] == 'human']}


def against(form, args, ids):
    """What keeps a call with these arguments from having this form."""
    fields = {field.rstrip('?'): words for field, words in form.items()}
    found = [f'{field} is not taken' for field in args if field not in fields and field != 'projectId']
    found += [f'{field} is missing' for field in form if not field.endswith('?') and field not in args]
    for field, words in fields.items():
        if words and field in args:
            of_board = field.endswith('Id')
            if args[field] not in ([i for word in words for i in ids()[word]] if of_board else words):
                found.append(f"{field} has to be {'the id of ' if of_board else ''}{' or '.join(words)}")
    return found


def refusal(call, cfg):
    """Why the call of a tool does not go to the server, or None."""
    name, ids = call['name'], functools.lru_cache(None)(lambda: board_ids(cfg))
    if name not in TOOLS:
        return f'REFUSED {name}: the conductor does not have this tool'
    try:
        found = [against(form, call.get('arguments') or {}, ids) for form in FORMS.get(name, ())]
    except PacaError as exc:
        return f'REFUSED {name}: the ids of the board cannot be read, so nothing was sent: {exc}'
    if found and all(found):
        return f"REFUSED {name}: {'; or '.join(', '.join(words) for words in sorted(found, key=len))}"
    return None


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)      # end at once, as on SIGTERM: a thread may be reading stdin
    cfg = load()
    if not board_on(cfg):                             # a profile from before the switch still starts this
        sys.exit('the board is switched off (paca.enabled), so its MCP server is not started')
    require_valid(cfg)
    paca, mcp = cfg['paca'], cfg['paca']['mcp']
    try:
        Paca(cfg)                                     # says which setting is empty
        key = read_key(paca['key_file'])
    except PacaError as exc:
        sys.exit(f'configuration_error: {exc}')
    server = subprocess.Popen(
        [mcp['runner'], '-y', f"{mcp['package']}@{mcp['version']}"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=dict({name: os.environ[name] for name in PASSED if name in os.environ}, PACA_API_KEY=key,
                 PACA_API_URL=paca['url'].rstrip('/'), PACA_PROJECT_ID=paca['project_id']))

    def write(stream, line):                          # two threads may: one write() of a line stays whole
        stream.write(line.replace(key.encode(), b'<key>'))
        stream.flush()

    def send(stream, message):
        write(stream, json.dumps(message).encode() + b'\n')

    def from_client():
        with server.stdin:                            # closed at the end, which ends the server
            for line in sys.stdin.buffer:
                message = json.loads(line)
                why = message.get('method') == 'tools/call' and refusal(message['params'], cfg)
                if why:
                    send(sys.stdout.buffer, {'jsonrpc': '2.0', 'id': message['id'], 'result': {
                        'content': [{'type': 'text', 'text': why}], 'isError': True}})
                else:
                    send(server.stdin, message)

    def errors():
        for line in server.stderr:
            write(sys.stderr.buffer, line)

    log = threading.Thread(target=errors, daemon=True)
    log.start()
    threading.Thread(target=from_client, daemon=True).start()
    for line in server.stdout:
        try:
            message = json.loads(line)
            result = message.get('result') or {}
        except (ValueError, AttributeError):          # no message, but something that a plugin printed
            write(sys.stderr.buffer, line)
            continue
        if 'tools' in result:
            result['tools'] = [tool for tool in result['tools'] if tool['name'] in TOOLS]
        send(sys.stdout.buffer, message)
    code = server.wait()
    log.join(LAST_ERRORS_SECONDS)
    os._exit(code)                                    # the other thread may still be reading stdin
