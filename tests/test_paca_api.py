"""shared/paca/api.py against a local stand-in for Paca: it answers as the source of the pinned release
says, two items to a page. No real server was asked, so these tests also hold the assumptions that
the module lists."""
import contextlib
import gc
import io
import itertools
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.parse
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, os.path.join(ROOT, 'bin'))
from shared.paca.api import Paca, PacaError  # noqa: E402
from workplace import PACA_NAMES  # noqa: E402

KEY = 'paca-key-3f9a7c'


def uid(n):
    return f'00000000-0000-4000-8000-{n:012d}'


PROJECT = uid(1)
BASE = f'/api/v1/projects/{PROJECT}'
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
        self.answer(status, {'success': True, 'data': data})

    do_POST = do_PATCH

    def write(self, path, body):
        for t in self.server.tasks:
            here = f"/tasks/{t['id']}"
            if (self.command, path) == ('PATCH', here):
                version = (self.headers.get('If-Match') or '').strip('"')
                if version and int(version) != t['version']:
                    return 412, 'VERSION_CONFLICT'
                t.update(body, version=t.get('version', 0) + 1)
                return 200, t
            if (self.command, path) == ('POST', here + '/activities/comments'):
                if not body['content']['text'].strip():
                    return 400, 'ACTIVITY_CONTENT_INVALID'
                new = dict(activity(26, 'comment', CONDUCTOR, 'Conductor', body['content']), id=uid(next(self.server.ids)))
                self.server.activities.setdefault(t['task_number'], []).insert(0, new)
                return 201, new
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
        if isinstance(data, list):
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
                                ('parent_task_id', 'parent_task_id'), ('assignee_ids', 'assignee_ids')):
                wanted = {x for x in query.get(name, '').split(',') if x}
                if wanted:   # an empty filter is no filter
                    rows = [t for t in rows if wanted & set(
                        t[field] if field == 'assignee_ids' else [t.get(field)])]
            return rows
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
    """The stand-in and its board; the tests of story.py use it too."""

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
                         member(HELPER, 'agent', 'helper', '', 'Editor', 'Viewer')]}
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
        self.server.lists['/members'] += [member(i, 'service_account', '', role) for role, i in roles.items()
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
                      lambda: self.paca.add_comment('DEV-8', 'Hello')):
            self.server.tasks[1] = task(8, 'Story', 'Todo', [DANA, CONDUCTOR], 30)
            self.server.activities[8] = []
            self.server.instead = None
            self.server.writes.clear()
            yield write

    def answer_writes_with(self, *instead):
        self.server.meanwhile = lambda: setattr(self.server, 'instead', instead)


class PacaTest(PacaCase):
    # What it reads --------------------------------------------------------------------
    def test_tasks_by_status_assignee_and_type(self):
        rows = self.paca.tasks(['Backlog', 'Todo'], [CONDUCTOR], ['Story'])
        self.assertEqual([t['key'] for t in rows], ['DEV-7', 'DEV-8', 'DEV-14'])
        self.assertEqual(rows[1], {'id': uid(108), 'key': 'DEV-8', 'number': 8, 'title': 'Title 8', 'importance': 30,
                                   'assignees': [DANA, CONDUCTOR], 'type': 'Story', 'status': 'Todo',
                                   'parent': '', 'version': 208, 'reporter': '', 'description': None})
        self.assertEqual([q.get('cursor') for q in self.asked('/tasks')], [None, '2'])
        self.assertEqual([q.get('cursor') for q in self.asked('/task-statuses')], [None, '2', '4'])   # read once

    def test_one_task_by_its_key_or_its_id(self):
        by_key = self.paca.task('DEV-12')
        self.assertEqual((by_key['id'], by_key['importance'], by_key['status']), (uid(112), 3, 'Done'))
        self.assertEqual(self.paca.task(uid(112)), by_key)
        self.assertEqual(self.paca.task(uid(109))['key'], 'DEV-9')
        for ref in ('DEV-99', uid(599)):                  # story.py takes a Story for deleted by this
            exc = self.fails(self.paca.task, ref)
            self.assertEqual((exc.status, 'TASK_NOT_FOUND' in str(exc)), (404, True))

    def test_a_task_with_its_reporter_and_its_description(self):
        blocks = [{'type': 'paragraph', 'content': [{'type': 'text', 'text': 'Why.'}]}]
        self.server.tasks[1].update(reporter_id=HELPER, description=blocks)
        found = self.paca.task('DEV-8')
        self.assertEqual((found['reporter'], found['description']), (HELPER, blocks))

    def test_a_task_without_type_and_status(self):
        found = self.paca.task('DEV-16')
        self.assertEqual((found['type'], found['status']), ('', ''))

    def test_what_is_no_task_of_this_project_is_not_asked_for(self):
        for ref in ('OPS-8', 'DEV-0', 'dev-8', 'DEV-8/links', '8', ''):
            for call in (self.paca.task, self.paca.subtasks, self.paca.blockers, self.paca.comments):
                self.assertIn(repr(ref), str(self.fails(call, ref)))
            self.assertIn(repr(ref), str(self.fails(self.paca.set_status, ref, 'Done', 'Todo', [DANA])))
            self.assertIn(repr(ref), str(self.fails(self.paca.add_comment, ref, 'Hello')))
        self.assertEqual(self.sent(), [])
        self.assertEqual([path for path, _ in self.server.seen if path.startswith('/tasks')], [])

    def test_subtasks_are_the_direct_ones(self):
        for ref in ('DEV-8', uid(108)):
            self.assertEqual([t['key'] for t in self.paca.subtasks(ref)], ['DEV-10', 'DEV-11', 'DEV-12'])
        self.assertEqual([t['key'] for t in self.paca.subtasks(uid(110))], ['DEV-13'])

    def test_blockers_are_the_tasks_that_block_this_one(self):
        self.assertEqual([(t['key'], t['status']) for t in self.paca.blockers('DEV-8')],
                         [('DEV-9', 'Todo'), ('DEV-12', 'Done')])
        self.assertEqual([t['key'] for t in self.paca.blockers('DEV-14')], ['DEV-8'])
        self.assertEqual(self.paca.blockers('DEV-9'), [])

    def test_a_blocker_the_key_may_not_read_is_not_done(self):
        self.server.links.append((uid(999), uid(114), 'blocks'))
        hidden = self.paca.blockers('DEV-14')[1]
        self.assertEqual((hidden['id'], hidden['key'], hidden['status']), (uid(999), '', ''))

    def test_blockers_and_their_blockers_with_one_look_at_the_project(self):
        self.server.links += [(uid(999), uid(108), 'blocks'), (uid(107), uid(109), 'blocks'), (uid(110), uid(112), 'blocks')]
        found = self.paca.blockers_through([uid(114), uid(108)], 'Done')
        self.assertEqual({i: [t['key'] for t in rows] for i, rows in found.items()}, {
            uid(114): ['DEV-8'], uid(108): ['DEV-9', 'DEV-12', ''], uid(109): ['DEV-7'], uid(107): []})
        self.assertEqual(found[uid(108)], self.paca.blockers('DEV-8'))
        self.assertEqual(len(self.asked('')), 2)   # one for each of the two calls

    def test_comments_with_their_authors(self):
        rows = self.paca.comments('DEV-8')
        self.assertEqual([(c['author'], c['author_name']) for c in rows],
                         [(DANA, 'Dana Kim'), (DEVELOPER, 'Developer'), ('', '')])
        self.assertEqual(rows[0]['content'], {'text': 'The second.'})
        self.assertEqual(rows[1]['content'][0]['content'][0]['text'], 'Which one?')
        self.assertEqual(rows[1]['created_at'], '2026-12-22T08:00:00Z')
        self.assertEqual([c['author'] for c in self.paca.comments(uid(107))], [HELPER])
        self.assertEqual(self.paca.comments('DEV-9'), [])

    def test_the_projects_own_setup(self):
        self.assertEqual([(m['id'], m['name'], m['kind']) for m in self.paca.members()],
                         [(DANA, 'Dana Kim', 'human'), (CONDUCTOR, 'Conductor', 'service_account'),
                          (DEVELOPER, 'Developer', 'service_account'), (HELPER, 'helper', 'agent')])
        self.assertEqual([(m['account'], m['roles']) for m in self.paca.members()],
                         [(uid(41), []), (uid(42), []), (uid(43), []), (uid(44), ['Editor', 'Viewer'])])
        self.assertEqual({s['name']: s['id'] for s in self.paca.statuses()}, STATUS)
        self.assertEqual({t['name']: t['id'] for t in self.paca.types()}, TYPE)
        self.assertEqual(self.paca.fields()[1], {'key': 'risk', 'name': 'Risk level', 'type': 'select'})
        self.assertEqual((self.paca.task_prefix(), self.paca.version()), ('DEV', 'v0.24.0'))

    # The key --------------------------------------------------------------------------
    def test_a_key_file_open_to_others_is_refused(self):
        for mode in (0o644, 0o640, 0o604, 0o620):
            self.write_key(KEY, mode)
            self.assertIn(self.key_file, str(self.fails(self.paca.task_prefix)))
        os.remove(self.key_file)
        self.assertIn(self.key_file, str(self.fails(self.paca.task_prefix)))
        self.assertEqual(self.server.seen, [])

    def test_a_file_that_does_not_hold_one_key(self):
        for text in ('', KEY + '\nsecond line', KEY + '\u00e9'):
            self.write_key(text)
            self.assertIn('does not hold one key', str(self.fails(self.paca.task_prefix)))

    def test_the_key_is_in_no_error_and_no_output(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), warnings.catch_warnings():
            warnings.simplefilter('always')   # ResourceWarning too
            # An answer that repeats the request; the second one is cut in the middle of the key.
            for status, before in ((500, ''), (500, 'x' * 180), (0, '')):
                self.server.instead = (status, f'{before}X-API-Key: {KEY}\r\n'.encode())
                error = self.fails(self.paca.task_prefix)
                self.assertEqual(error.status, status)
                self.assertIn('X-API-Key: <key>', str(error))
                self.assertNotIn(KEY[:6], str(error))
            self.server.instead = (500, b'', (), f'bad {KEY}')
            self.assertIn('bad <key>', str(self.fails(self.paca.task_prefix)))
            for status in (400, 500, 0):
                self.answer_writes_with(status, f'X-API-Key: {KEY}\r\n'.encode())
                for write in self.each_write():
                    self.assertIn('X-API-Key: <key>', str(self.fails(write)))
            gc.collect()
        self.assertEqual(out.getvalue(), '')

    def test_a_refused_key_is_read_again(self):
        self.paca.task('DEV-8')
        self.server.key = 'paca-key-new'
        self.assertEqual(self.fails(self.paca.task, 'DEV-8').status, 401)
        self.write_key('paca-key-new')
        self.assertEqual(self.paca.task('DEV-8')['number'], 8)

    # The transport --------------------------------------------------------------------
    def test_a_redirect_is_not_followed(self):
        for status in (301, 302, 307, 308):
            self.server.seen.clear()
            self.server.instead = (status, b'', {'Location': '/elsewhere'})
            self.assertEqual(self.fails(self.paca.task_prefix).status, status)
            self.assertEqual([path for path, _ in self.server.seen], [''])

    def test_an_error_carries_its_status_and_what_paca_says(self):
        self.server.instead = (429, {'success': False, 'error': 'too many requests'})
        error = self.fails(self.paca.task_prefix)
        self.assertEqual(error.status, 429)
        self.assertIn('too many requests', str(error))

    def test_an_answer_that_is_not_pacas(self):
        for body in (b'<html>Sign in</html>', b'\xff', [], {'data': {'items': []}}, {'success': True},
                     {'success': False, 'data': {'items': []}}, {'success': True, 'data': []},
                     {'success': True, 'data': {'items': None}}):
            self.server.instead = (200, body)
            self.assertEqual(self.fails(self.paca.statuses).status, 0, body)

    def test_a_broken_connection(self):
        for status, named in ((200, 0), (500, 500)):
            self.server.instead = (status, b'{"succ', {'Content-Length': '90'})
            self.assertEqual(self.fails(self.paca.statuses).status, named)
        self.server.shutdown()
        self.server.server_close()
        self.assertEqual(self.fails(self.paca.statuses).status, 0)

    # Names ----------------------------------------------------------------------------
    def test_what_the_project_lacks_is_named_and_never_asked_for(self):
        cases = (((['Todo', 'Testing'], [CONDUCTOR], ['Story']), "no status 'Testing'", 'In Progress'),
                 ((['Todo'], [uid(39)], ['Story']), f"no member '{uid(39)}'", f'Conductor ({CONDUCTOR})'),
                 ((['Todo'], [CONDUCTOR], ['Saga']), "no type 'Saga'", 'Epic'),
                 ((['Todo'], [CONDUCTOR], ['']), "no type ''", 'Epic'),
                 (([], [CONDUCTOR], ['Story']), 'no status', ''),
                 ((['Todo'], [], ['Story']), 'no member', ''),
                 ((['Todo'], [CONDUCTOR], []), 'no type', ''),
                 ((iter(()), [CONDUCTOR], ['Story']), 'no status', ''))   # an iterator is always true
        for args, missing, has in cases:
            text = str(self.fails(self.paca.tasks, *args))
            self.assertIn(missing, text)
            self.assertIn(has, text)
        self.assertEqual(self.asked('/tasks'), [])

    def test_a_name_that_two_statuses_share_is_an_error(self):
        self.server.lists['/task-statuses'].append({'id': uid(19), 'name': 'Todo'})
        self.assertIn("2 status 'Todo'", str(self.fails(self.paca.tasks, ['Todo'], [CONDUCTOR], ['Story'])))

    def test_every_read_sees_the_project_as_it_is_now(self):
        self.assertEqual(self.paca.task('DEV-7')['status'], 'Backlog')
        self.server.lists['/task-statuses'][1]['name'] = 'Later'
        self.assertIn("no status 'Backlog'", str(self.fails(self.paca.tasks, ['Backlog'], [CONDUCTOR], ['Story'])))
        self.assertEqual(self.paca.task('DEV-7')['status'], 'Later')
        self.server.prefix = 'NEW'
        self.assertIn("the project's is 'NEW'", str(self.fails(self.paca.task, 'DEV-7')))

    def test_a_status_that_the_project_does_not_list(self):
        self.server.tasks[0]['status_id'] = uid(19)
        self.assertIn(uid(19), str(self.fails(self.paca.task, 'DEV-7')))

    def test_settings_that_do_not_fit_the_project(self):
        self.cfg['paca']['task_prefix'] = 'OPS'
        self.assertIn("'OPS', the project's is 'DEV'", str(self.fails(self.paca.task, 'OPS-8')))
        self.cfg['paca']['task_prefix'] = ''
        self.assertIn('paca.task_prefix', str(self.fails(Paca, self.cfg)))

    # What it writes -------------------------------------------------------------------
    def test_a_new_status(self):
        self.paca.set_status('DEV-8', 'In Progress', 'Todo', [CONDUCTOR, DANA])
        self.assertEqual(self.sent(), [('PATCH', f'/tasks/{uid(108)}', {'status_id': STATUS['In Progress']}, '"208"')])
        self.assertEqual(self.server.writes[0][3]['Content-Type'], 'application/json')
        found = self.paca.task('DEV-8')
        self.assertEqual((found['status'], found['assignees']), ('In Progress', [DANA, CONDUCTOR]))
        self.paca.set_status(uid(107), 'Done', 'Backlog', [CONDUCTOR])
        self.assertEqual(self.paca.task('DEV-7')['status'], 'Done')

    def test_new_assignees(self):
        self.paca.set_assignees('DEV-8', iter([DEVELOPER, DANA, DEVELOPER]), 'Todo', iter([DANA, CONDUCTOR]))
        self.paca.set_assignees('DEV-11', [HELPER], 'Todo', [])   # nobody had it
        self.assertEqual(self.sent(), [
            ('PATCH', f'/tasks/{uid(108)}', {'assignee_ids': [DANA, DEVELOPER]}, '"208"'),
            ('PATCH', f'/tasks/{uid(111)}', {'assignee_ids': [HELPER]}, '"211"')])
        self.assertEqual(self.paca.task('DEV-8')['status'], 'Todo')

    def test_a_new_status_and_new_assignees_in_one_request(self):
        new = 'In Progress', [HELPER, DEVELOPER], 'Todo', [DANA, CONDUCTOR]
        for args, outcome in (((*new, 207), 'conflict'), (('In Progress', [], *new[2:], 208), '')):
            self.assertEqual(self.fails(self.paca.set_status_and_assignees, 'DEV-8', *args).outcome, outcome)
        self.paca.set_status_and_assignees('DEV-8', *new, 208)
        self.assertEqual(self.sent(), [('PATCH', f'/tasks/{uid(108)}', {
            'status_id': STATUS['In Progress'], 'assignee_ids': [DEVELOPER, HELPER]}, '"208"')])
        self.assertEqual(self.paca.task('DEV-8')['version'], 209)

    def test_a_comment_is_added_whatever_the_task_is_like(self):
        self.server.meanwhile = lambda: self.server.tasks[2].update(version=999, assignee_ids=[])
        ids = [self.paca.add_comment(ref, 'One line,\nand one for @dana') for ref in ('DEV-9', uid(109))]
        comment = ('POST', f'/tasks/{uid(109)}/activities/comments',
                   {'content': {'text': 'One line,\nand one for @dana'}}, None)
        self.assertEqual(self.sent(), [comment, comment])
        self.assertEqual([path for path, _ in self.server.seen], ['', '/tasks/by-number/9', ''])
        self.assertEqual([(c['author'], c['content']) for c in self.paca.comments('DEV-9')],
                         [(CONDUCTOR, comment[2]['content'])] * 2)
        self.assertEqual([c['id'] for c in self.paca.comments('DEV-9')], ids[::-1])

    def test_a_task_that_is_not_as_expected_is_left_alone(self):
        cases = (('DEV-8', 'Backlog', [DANA, CONDUCTOR], "status 'Todo'", "status 'Backlog'"),
                 ('DEV-8', 'Todo', [DANA], f'Conductor ({CONDUCTOR})', f'assigned to Dana Kim ({DANA})'),
                 ('DEV-8', 'Todo', [DANA, CONDUCTOR, HELPER], f'Conductor ({CONDUCTOR})', f'helper ({HELPER})'),
                 ('DEV-8', 'Todo', [], f'Conductor ({CONDUCTOR})', 'assigned to nobody'),
                 ('DEV-11', 'Todo', [DANA], 'assigned to nobody', f'Dana Kim ({DANA})'),
                 ('DEV-16', 'Todo', [], 'status None', "status 'Todo'"),
                 ('DEV-7', 'Todo', [], f"status '{uid(19)}', assigned to {uid(39)}", 'nobody'))
        self.server.tasks[0].update(status_id=uid(19), assignee_ids=[uid(39)])   # what the project no longer lists
        for versioned in (True, False):
            for ref, status, assignees, found, expected in cases:
                # The second value is the one the task has: it is compared all the same.
                for write in (lambda: self.paca.set_status(ref, 'Review', status, assignees),
                              lambda: self.paca.set_status(ref, 'Todo', status, assignees),
                              lambda: self.paca.set_assignees(ref, [DANA, CONDUCTOR], status, assignees)):
                    error = self.fails(write)
                    self.assertEqual((error.status, error.outcome), (0, 'conflict'))
                    has, _, wanted = str(error).partition('; expected was ')
                    self.assertIn(f'nothing was changed: {ref} has ', has)
                    self.assertIn(found, has)
                    self.assertIn(expected, wanted)
            for t in self.server.tasks:
                t.pop('version', None)
        self.assertEqual(self.sent(), [])

    def test_every_write_reads_the_task_again(self):
        del self.server.tasks[1]['version']   # so that Paca itself would not refuse
        self.paca.set_status('DEV-8', 'Todo', 'Todo', [DANA, CONDUCTOR])   # nothing to send
        self.server.tasks[1]['assignee_ids'] = [DEVELOPER]
        error = self.fails(self.paca.set_status, 'DEV-8', 'Review', 'Todo', [DANA, CONDUCTOR])
        self.assertEqual(error.outcome, 'conflict')
        self.assertIn(f'assigned to Developer ({DEVELOPER})', str(error))
        self.assertEqual(self.sent(), [])

    def test_the_version_that_is_sent(self):
        self.server.tasks[1]['version'] = 0
        self.paca.set_status('DEV-8', 'Review', 'Todo', [DANA, CONDUCTOR])
        del self.server.tasks[0]['version']
        self.paca.set_status('DEV-7', 'Review', 'Backlog', [CONDUCTOR])
        self.assertEqual([version for *_, version in self.sent()], ['"0"', None])

    def test_a_write_is_bound_to_the_version_that_the_caller_read(self):
        both = [DANA, CONDUCTOR]
        for write, args in ((self.paca.set_status, ('Review', 'Todo', both)),
                            (self.paca.set_assignees, ([DEVELOPER], 'Todo', both))):
            self.server.tasks[1] = task(8, 'Story', 'Todo', both, 30)
            self.server.writes.clear()
            for version in (207, 209):
                error = self.fails(write, 'DEV-8', *args, version)
                self.assertEqual((error.status, error.outcome, self.sent()), (0, 'conflict', []))
            write('DEV-8', *args, 208)
            self.assertEqual([version for *_, version in self.sent()], ['"208"'])

    def test_what_the_project_lacks_is_never_written(self):
        both = [DANA, CONDUCTOR]
        for write, args, missing in (
                (self.paca.set_status, ('Testing', 'Todo', both), "no status 'Testing'"),
                (self.paca.set_status, ('Done', 'Testing', both), "no status 'Testing'"),
                (self.paca.set_status, ('Done', 'Todo', [DANA, uid(39)]), f"no member '{uid(39)}'"),
                (self.paca.set_assignees, ([DANA, uid(39)], 'Todo', both), f"no member '{uid(39)}'"),
                (self.paca.set_assignees, ([DANA], 'Testing', both), "no status 'Testing'"),
                (self.paca.set_assignees, ([DANA], 'Todo', [uid(39)]), f"no member '{uid(39)}'"),
                (self.paca.set_assignees, ([], 'Todo', both), 'no new assignee'),
                (self.paca.set_assignees, (iter(()), 'Todo', both), 'no new assignee')):
            error = self.fails(write, 'DEV-8', *args)
            self.assertIn(missing, str(error))
            self.assertEqual(error.outcome, '')
        self.server.lists['/task-statuses'].append({'id': uid(19), 'name': 'Todo'})
        self.assertIn("2 status 'Todo'", str(self.fails(self.paca.set_status, 'DEV-8', 'Done', 'Todo', both)))
        self.assertIn("2 status 'Todo'", str(self.fails(self.paca.set_status, 'DEV-7', 'Todo', 'Backlog', [CONDUCTOR])))
        self.assertEqual(self.sent(), [])

    def test_a_write_that_would_change_nothing_is_not_sent(self):
        self.paca.set_status('DEV-8', 'Todo', 'Todo', [DANA, CONDUCTOR])
        self.paca.set_assignees('DEV-8', [CONDUCTOR, DANA], 'Todo', [DANA, CONDUCTOR])
        self.assertEqual(self.sent(), [])

    def test_a_task_that_changes_after_the_read_is_left_alone(self):
        def change():
            self.server.tasks[1].update(importance=31, version=209)
        cut = (412, b'{"succ', {'Content-Length': '90'})
        for meanwhile in (change, *(lambda i=i: setattr(self.server, 'instead', i)
                                    for i in (cut, (412, b'<html>'), (412, b'')))):
            self.server.meanwhile = meanwhile
            for write in itertools.islice(self.each_write(), 3):   # the writes to a task
                error = self.fails(write)
                self.assertEqual((error.status, error.outcome), (412, 'conflict'))
                self.assertIn('nothing was changed', str(error))
                self.assertEqual([version for *_, version in self.sent()], ['"208"'])
                now = self.server.tasks[1]
                self.assertEqual((now['status_id'], now['assignee_ids']), (STATUS['Todo'], [DANA, CONDUCTOR]))

    def test_a_refused_write_was_not_done(self):
        for instead in ((403, {'success': False, 'error': 'forbidden'}), (409, b'{"succ', {'Content-Length': '90'}),
                        (429, b'')):
            self.answer_writes_with(*instead)
            for write in self.each_write():
                error = self.fails(write)
                self.assertEqual((error.status, error.outcome, len(self.sent())), (instead[0], '', 1))
        self.server.meanwhile = lambda: None
        self.server.instead = None
        self.assertEqual(self.fails(self.paca.add_comment, 'DEV-8', ' ').status, 400)

    def test_a_write_whose_answer_is_lost_has_an_unknown_outcome(self):
        over = threading.Event()
        self.addCleanup(over.set)
        for lose, status in ((lambda paca: None, 0), (lambda paca: over.wait(5), 0),
                             (lambda paca: paca.answer(200, b'{"succ', {'Content-Length': '90'}), 0),
                             (lambda paca: paca.answer(200, b'<html>Sign in</html>'), 0),
                             (lambda paca: paca.answer(200, {'success': False}), 0),
                             (lambda paca: paca.answer(500, {'success': False}), 500),
                             (lambda paca: paca.answer(504, b'{"succ', {'Content-Length': '90'}), 504)):
            self.server.lose = lose
            for write in self.each_write():
                with unittest.mock.patch('shared.paca.api.TIMEOUT', 0.5):
                    error = self.fails(write)
                self.assertEqual((error.status, error.outcome, len(self.sent())), (status, 'unknown', 1))
                self.assertIn('the outcome of this write is unknown', str(error))
                now = self.server.tasks[1]   # it was done
                self.assertTrue(now['version'] == 209 or self.server.activities[8])

    def test_a_write_that_never_reached_paca_was_not_done(self):
        read = self.paca._raw

        def read_and_stop(*args):
            found = read(*args)
            self.server.shutdown()
            self.server.server_close()
            return found
        self.paca._raw = read_and_stop
        error = self.fails(self.paca.set_status, 'DEV-8', 'Review', 'Todo', [DANA, CONDUCTOR])
        self.assertEqual((error.status, error.outcome), (0, ''))

    def test_a_write_does_not_follow_a_redirect(self):
        for status in (301, 302, 303, 307, 308):
            self.answer_writes_with(status, b'', {'Location': '/elsewhere'})
            for write in self.each_write():
                error = self.fails(write)
                self.assertEqual((error.status, error.outcome, len(self.sent())), (status, 'unknown', 1))
        self.assertEqual([path for path, _ in self.server.seen if 'elsewhere' in path], [])


if __name__ == '__main__':
    unittest.main()
