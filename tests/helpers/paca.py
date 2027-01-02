"""Stands in for Paca, the board: a local server that answers as Paca does, and a test case with a project on it."""
import itertools
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from shared.paca.api import Paca, PacaError
from shared.settings import PACA_NAMES

KEY = 'paca-key-3f9a7c'


def uid(n):
    return f'00000000-0000-4000-8000-{n:012d}'


PROJECT = uid(1)
BASE = f'/api/v1/projects/{PROJECT}'
TIME_LOGGING = f'/api/v1/plugins/com.paca.time-logging/projects/{PROJECT}'
STATUS = {name: uid(11 + i) for i, name in
          enumerate(('Refinement', 'Backlog', 'Todo', 'In Progress', 'Review', 'Done'))}
TYPE = {name: uid(21 + i) for i, name in enumerate(('Task', 'Bug', 'Story', 'Epic'))}
DANA, CONDUCTOR, DEVELOPER, HELPER = (uid(n) for n in (31, 32, 33, 34))


def member(member_id, kind, username, full_name, *roles):
    out = {'id': member_id, 'user_id': uid(0), 'username': username, 'full_name': full_name, 'member_type': kind,
           'roles': [{'id': uid(80 + i), 'name': name} for i, name in enumerate(roles)]}
    field = {'human': 'user_id', 'agent': 'agent_id', 'service_account': 'service_account_id'}[kind]
    out[field] = member_id.replace('00003', '00004')   # the account is not the member
    return out


def task(number, kind, status, assignees=(), importance=0, parent=None):
    out = {'id': uid(100 + number), 'task_number': number, 'title': f'Title {number}', 'importance': importance,
           'assignee_ids': list(assignees), 'custom_fields': {}, 'version': 200 + number}
    for field, value in (('task_type_id', TYPE.get(kind)), ('status_id', STATUS.get(status)),
                         ('parent_task_id', parent and uid(100 + parent))):
        if value:
            out[field] = value
    return out


def activity(number, kind, actor, name, content):
    out = {'id': uid(500 + number), 'activity_type': kind, 'actor_name': name, 'actor_username': '',
           'content': content, 'created_at': f'2026-12-{number:02d}T08:00:00Z'}
    return dict(out, actor_id=actor) if actor else out


def block(kind, text='', *children, styles=(), **props):
    """As Paca's editor and its MCP server write one."""
    return {'id': 'b1', 'type': kind, 'props': dict(textColor='default', **props), 'children': list(children),
            'content': [{'type': 'text', 'text': text, 'styles': dict.fromkeys(styles, True)}] if text else []}


def heading(text, **more):
    return block('heading', text, level=2, **more)


def story(*criteria, goal=heading('Goal'), after=()):
    """The description of a Story, in the form that commands/story_check.py checks."""
    return [goal, block('paragraph', 'A private reason.'), heading('Acceptance criteria'),
            *(criteria or (block('bulletListItem', 'One\nand on.'), block('numberedListItem', 'Two.'))),
            heading('Out of scope'), block('paragraph', 'Nothing.'), *after, block('paragraph')]


class StandIn(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, status, body, headers=(), reason=None):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        if not status:   # no HTTP at all
            return self.wfile.write(raw)
        self.send_response(status, reason)
        for name, value in dict({'Content-Length': str(len(raw))}, **dict(headers)).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(raw)

    def route(self):
        url = urllib.parse.urlsplit(self.path)
        path = url.path[len(BASE):] if url.path.startswith(BASE) else f'not a route: {url.path}'
        if url.path.startswith('/api/v1/plugins/'):     # outside the project, so all of it
            path = url.path
        return path, dict(urllib.parse.parse_qsl(url.query))

    def do_PATCH(self):
        paca = self.server
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        paca.writes.append((self.command, self.route()[0], body, self.headers))
        paca.meanwhile()
        if paca.instead:
            return self.answer(*paca.instead)
        if self.headers.get('X-API-Key') != paca.key:
            return self.answer(401, {'success': False, 'error_code': 'UNAUTHENTICATED', 'error': 'no such key'})
        status, data = self.write(self.route()[0], body)
        if status >= 400:
            return self.answer(status, {'success': False, 'error_code': data, 'error': 'refused'})
        if paca.lose:   # done, and the answer does not arrive as it should
            return paca.lose(self)
        self.answer(status, b'' if status == 204 else {'success': True, 'data': data})

    def do_POST(self):
        if self.route()[0] == '/members/me/permissions/check':      # a question: it writes nothing
            return self.answer_permissions()
        self.do_PATCH()

    def answer_permissions(self):
        paca = self.server
        checks = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['checks']
        paca.permission_checks.append([(check['action'], check['resource']) for check in checks])
        if paca.instead or paca.instead_of_permissions:
            return self.answer(*paca.instead or paca.instead_of_permissions)
        if self.headers.get('X-API-Key') != paca.key:
            return self.answer(401, {'success': False, 'error_code': 'UNAUTHENTICATED', 'error': 'no such key'})
        self.answer(200, {'success': True, 'data': {
            'allowed': [check not in paca.refused_permissions for check in paca.permission_checks[-1]]}})

    def write(self, path, body):
        if path.startswith('/api/v1/plugins/') and not (self.server.time_logging and path.startswith(TIME_LOGGING)):
            return 404, 'PLUGIN_NOT_FOUND'
        for t in self.server.tasks:
            here = f"/tasks/{t['id']}"
            if (self.command, path) == ('PATCH', here):
                version = (self.headers.get('If-Match') or '').strip('"')
                if version and int(version) != t['version']:
                    return 412, 'VERSION_CONFLICT'
                if 'custom_fields' in body:     # these are merged
                    body = {**body, 'custom_fields': {**t['custom_fields'], **body['custom_fields']}}
                t.update(body, version=t.get('version', 0) + 1)
                return 200, t
            if (self.command, path) == ('POST', here + '/activities/comments'):
                if not body['content']['text'].strip():
                    return 400, 'ACTIVITY_CONTENT_INVALID'
                new = dict(activity(26, 'comment', CONDUCTOR, 'Conductor', body['content']), id=uid(next(self.server.ids)))
                self.server.activities.setdefault(t['task_number'], []).insert(0, new)
                return 201, new
            if (self.command, path) == ('POST', here + '/git/change-requests'):
                self.server.linked_pull_requests.add((t['id'], body['repository_id'], body['number']))
                return 204, None
            if (self.command, path) == ('POST', f"{TIME_LOGGING}/tasks/{t['id']}/time-logs"):
                self.server.activities.setdefault(t['task_number'], []).insert(
                    0, activity(27, 'task.time_log.created', CONDUCTOR, 'Conductor', body))
                return 201, {'id': uid(next(self.server.ids)), 'task_id': t['id'], 'member_id': CONDUCTOR, **body}
        return 404, 'TASK_NOT_FOUND'

    def do_GET(self):
        paca = self.server
        path, query = self.route()
        paca.seen.append((path, query))
        if paca.instead:
            return self.answer(*paca.instead)
        if self.path == '/api/v1/version':   # the one route that needs no key
            return self.answer(200, {'success': True, 'data': {'current': paca.version}})
        if self.headers.get('X-API-Key') != paca.key:
            return self.answer(401, {'success': False, 'error_code': 'UNAUTHENTICATED', 'error': 'no such key'})
        if int(query.get('page_size', 1)) > 100:
            return self.answer(400, {'success': False, 'error_code': 'BAD_REQUEST', 'error': 'page_size'})
        data = self.data(path, query)
        if data is None:
            return self.answer(404, {'success': False, 'error_code': 'TASK_NOT_FOUND', 'error': 'task not found'})
        if isinstance(data, list) and path != '/git/repositories':     # the one list without pages
            start = int(query.get('cursor', 0))
            more = start + 2 < len(data)
            data = {'items': data[start:start + 2], 'next_cursor': str(start + 2) if more else None}
        self.answer(200, {'success': True, 'data': data, 'request_id': 'r1'})

    def data(self, path, query):
        paca = self.server
        if path == '':
            return {'id': PROJECT, 'name': 'Demo', 'task_id_prefix': paca.prefix}
        if path in paca.lists:
            return paca.lists[path]
        if path == '/tasks':
            rows = paca.tasks
            for name, field in (('status_ids', 'status_id'), ('task_type_ids', 'task_type_id'),
                                ('parent_task_id', 'parent_task_id'), ('assignee_ids', 'assignee_ids'),
                                ('reporter_ids', 'reporter_id')):
                wanted = {x for x in query.get(name, '').split(',') if x}
                if wanted:   # an empty filter is no filter
                    rows = [t for t in rows if wanted & set(
                        t[field] if field == 'assignee_ids' else [t.get(field)])]
            return [t for t in rows if query.get('assignee_id') != 'null' or not t['assignee_ids']]
        for t in paca.tasks:
            here = f"/tasks/{t['id']}"
            if path in (here, f"/tasks/by-number/{t['task_number']}"):
                return t
            if path == here + '/links':
                return self.links(t['id'])
            if path == here + '/activities':
                return paca.activities.get(t['task_number'], [])
        return None   # no such task, or no such route

    def links(self, task_id):
        rows = []
        for source, target, kind in self.server.links:
            if task_id in (source, target):
                other = target if task_id == source else source
                # One the key may not read: only its id, and Paca's empty values.
                linked = next((t for t in self.server.tasks if t['id'] == other),
                              {'id': other, 'task_number': 0, 'title': '', 'importance': 0,
                               'restricted': True, 'assignee_ids': []})
                rows.append({'source_task_id': source, 'target_task_id': target, 'link_type': kind,
                             'linked_task': linked})
        return rows


class PacaCase(unittest.TestCase):
    """The stand-in and its board; the tests of commands/story.py use it too."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.key_file = os.path.join(self.dir, 'paca.key')
        self.write_key(KEY + '\n')
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), StandIn)
        self.server.key, self.server.prefix, self.server.seen, self.server.instead = KEY, 'DEV', [], None
        self.server.writes, self.server.meanwhile, self.server.lose = [], lambda: None, None
        self.server.ids, self.server.version = itertools.count(700), 'v0.24.0'
        self.server.lists = {
            '/task-statuses': [{'id': i, 'name': n, 'category': 'todo'} for n, i in STATUS.items()],
            '/task-types': [{'id': i, 'name': n} for n, i in TYPE.items()],
            '/custom-fields': [
                {'id': uid(61), 'field_key': 'result', 'display_name': 'Result', 'field_type': 'text'},
                {'id': uid(62), 'field_key': 'risk', 'display_name': 'Risk level', 'field_type': 'select'},
                {'id': uid(63), 'field_key': 'cost', 'display_name': 'Cost', 'field_type': 'number'}],
            '/members': [member(DANA, 'human', 'dana', 'Dana Kim'),
                         member(CONDUCTOR, 'service_account', '', 'Conductor'),
                         member(DEVELOPER, 'service_account', '', 'Developer'),
                         member(HELPER, 'agent', 'helper', '', 'Editor', 'Viewer')],
            '/git/repositories': []}
        self.server.linked_pull_requests = set()    # (task id, repository id, number)
        self.server.permission_checks, self.server.refused_permissions = [], set()      # each (action, resource)
        self.server.instead_of_permissions = None
        self.server.time_logging = True             # the plugin is installed and switched on
        self.server.tasks = [
            task(7, 'Story', 'Backlog', [CONDUCTOR], 5),
            task(8, 'Story', 'Todo', [DANA, CONDUCTOR], 30),
            task(9, 'Story', 'Todo', [DANA], 40),
            task(10, 'Task', 'In Progress', [DEVELOPER], 2, parent=8),
            task(11, 'Bug', 'Todo', parent=8),
            task(12, 'Task', 'Done', [DEVELOPER], 3, parent=8),
            task(13, 'Task', 'Backlog', [CONDUCTOR], 4, parent=10),
            task(14, 'Story', 'Backlog', [CONDUCTOR], 9),
            task(15, 'Story', 'Review', [CONDUCTOR], 6),
            task(16, None, None)]
        self.server.links = [(uid(110), uid(108), 'relates_to'), (uid(109), uid(108), 'blocks'),
                             (uid(108), uid(114), 'blocks'), (uid(116), uid(108), 'duplicates'),
                             (uid(112), uid(108), 'blocks')]
        text = [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Which one?', 'styles': {}}]}]
        self.server.activities = {7: [activity(25, 'comment', HELPER, 'helper', {'text': 'On DEV-7.'})], 8: [
            activity(24, 'comment', DANA, 'Dana Kim', {'text': 'The second.'}),
            activity(23, 'task.updated', DEVELOPER, 'Developer', {'changes': []}),
            activity(22, 'comment', DEVELOPER, 'Developer', text),
            activity(21, 'comment', None, '', {'text': 'Written by someone who left.'})]}
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cfg = {'paca': {'url': f'http://127.0.0.1:{self.server.server_port}/', 'project_id': PROJECT,
                             'key_file': self.key_file, 'task_prefix': 'DEV'}}
        self.paca = Paca(self.cfg)

    def board(self, prefix, number):
        """Only the Story <prefix>-<number>, which may start, and a member for each role of the kit.
        Returns the settings of `paca` for it."""
        roles = dict(zip(PACA_NAMES['members'], (CONDUCTOR, DEVELOPER, *(uid(n) for n in range(35, 40)))))
        self.server.prefix = prefix
        self.server.tasks, self.server.links = [task(number, 'Story', 'Todo', [CONDUCTOR])], []
        self.server.lists['/members'] += [member(i, 'service_account', '', f'devloop-{role}') for role, i in roles.items()
                                          if i not in (CONDUCTOR, DEVELOPER)]
        return dict(self.cfg['paca'], task_prefix=prefix, members=roles)

    def write_key(self, text, mode=0o600):
        with open(self.key_file, 'w') as fh:
            fh.write(text)
        os.chmod(self.key_file, mode)

    def fails(self, call, *args):
        with self.assertRaises(PacaError) as caught:
            call(*args)
        self.assertNotIn(KEY, str(caught.exception))
        return caught.exception

    def asked(self, path):
        return [query for seen, query in self.server.seen if seen == path]

    def sent(self):
        return [(method, path, body, headers.get('If-Match')) for method, path, body, headers in self.server.writes]

    def each_write(self):
        """The writes, each to DEV-8 as it was at first and with an empty log."""
        expected = 'Todo', [DANA, CONDUCTOR]
        for write in (lambda: self.paca.set_status('DEV-8', 'Review', *expected),
                      lambda: self.paca.set_assignees('DEV-8', [DEVELOPER], *expected),
                      lambda: self.paca.set_status_and_assignees('DEV-8', 'Review', [DEVELOPER], *expected, 208),
                      lambda: self.paca.set_custom_fields(uid(108), {'cost': 4.72}),
                      lambda: self.paca.add_comment('DEV-8', 'Hello'),
                      lambda: self.paca.log_time(uid(108), '2026-12-30', 50, 'Hello')):
            self.server.tasks[1] = task(8, 'Story', 'Todo', [DANA, CONDUCTOR], 30)
            self.server.activities[8] = []
            self.server.instead = None
            self.server.writes.clear()
            yield write

    def answer_writes_with(self, *instead):
        self.server.meanwhile = lambda: setattr(self.server, 'instead', instead)
