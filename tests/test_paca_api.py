"""bin/paca_api.py against a local stand-in for Paca: it answers as the source of the pinned release
says, two items to a page. No real server was asked, so these tests also hold the assumptions that
the module lists."""
import contextlib
import gc
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.parse
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'bin'))
from paca_api import Paca, PacaError  # noqa: E402

KEY = 'paca-key-3f9a7c'


def uid(n):
    return f'00000000-0000-4000-8000-{n:012d}'


PROJECT = uid(1)
BASE = f'/api/v1/projects/{PROJECT}'
STATUS = {name: uid(11 + i) for i, name in
          enumerate(('Refinement', 'Backlog', 'Todo', 'In Progress', 'Review', 'Done'))}
TYPE = {name: uid(21 + i) for i, name in enumerate(('Task', 'Bug', 'Story', 'Epic'))}
DANA, CONDUCTOR, DEVELOPER, HELPER = (uid(n) for n in (31, 32, 33, 34))


def member(member_id, kind, username, full_name):
    out = {'id': member_id, 'user_id': uid(0), 'username': username, 'full_name': full_name, 'member_type': kind}
    if kind == 'service_account':
        out['service_account_id'] = member_id.replace('00003', '00004')   # the account is not the member
    return out


def task(number, kind, status, assignees=(), importance=0, parent=None):
    out = {'id': uid(100 + number), 'task_number': number, 'title': f'Title {number}', 'importance': importance,
           'assignee_ids': list(assignees), 'custom_fields': {}}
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

    def do_GET(self):
        paca = self.server
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        path = url.path[len(BASE):] if url.path.startswith(BASE) else f'not a route: {url.path}'
        paca.seen.append((path, query))
        if paca.instead:
            return self.answer(*paca.instead)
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


class PacaTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.key_file = os.path.join(self.dir, 'paca.key')
        self.write_key(KEY + '\n')
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), StandIn)
        self.server.key, self.server.prefix, self.server.seen, self.server.instead = KEY, 'DEV', [], None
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
                         member(HELPER, 'agent', 'helper', '')]}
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

    # What it reads --------------------------------------------------------------------
    def test_tasks_by_status_assignee_and_type(self):
        rows = self.paca.tasks(['Backlog', 'Todo'], [CONDUCTOR], ['Story'])
        self.assertEqual([t['key'] for t in rows], ['DEV-7', 'DEV-8', 'DEV-14'])
        self.assertEqual(rows[1], {'id': uid(108), 'key': 'DEV-8', 'number': 8, 'title': 'Title 8', 'importance': 30,
                                   'assignees': [DANA, CONDUCTOR], 'type': 'Story', 'status': 'Todo'})
        self.assertEqual([q.get('cursor') for q in self.asked('/tasks')], [None, '2'])
        self.assertEqual([q.get('cursor') for q in self.asked('/task-statuses')], [None, '2', '4'])   # read once

    def test_one_task_by_its_key_or_its_id(self):
        by_key = self.paca.task('DEV-12')
        self.assertEqual((by_key['id'], by_key['importance'], by_key['status']), (uid(112), 3, 'Done'))
        self.assertEqual(self.paca.task(uid(112)), by_key)
        self.assertEqual(self.paca.task(uid(109))['key'], 'DEV-9')
        self.assertEqual(self.fails(self.paca.task, 'DEV-99').status, 404)

    def test_a_task_without_type_and_status(self):
        found = self.paca.task('DEV-16')
        self.assertEqual((found['type'], found['status']), ('', ''))

    def test_what_is_no_task_of_this_project_is_not_asked_for(self):
        for ref in ('OPS-8', 'DEV-0', 'dev-8', 'DEV-8/links', '8', ''):
            for call in (self.paca.task, self.paca.subtasks, self.paca.blockers, self.paca.comments):
                self.assertIn(repr(ref), str(self.fails(call, ref)))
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
        self.assertEqual({s['name']: s['id'] for s in self.paca.statuses()}, STATUS)
        self.assertEqual({t['name']: t['id'] for t in self.paca.types()}, TYPE)
        self.assertEqual(self.paca.fields()[1], {'key': 'risk', 'name': 'Risk level', 'type': 'select'})
        self.assertEqual(self.paca.task_prefix(), 'DEV')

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
        for status in (200, 500):
            self.server.instead = (status, b'{"succ', {'Content-Length': '90'})
            self.assertEqual(self.fails(self.paca.statuses).status, 0)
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


if __name__ == '__main__':
    unittest.main()
