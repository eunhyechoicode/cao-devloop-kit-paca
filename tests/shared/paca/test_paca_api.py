"""shared/paca/api.py against a local stand-in for Paca: it answers as the source of the pinned release
says, two items to a page. No real server was asked, so these tests also hold the assumptions that
the module lists."""
import contextlib
import gc
import io
import itertools
import os
import threading
import unittest
import unittest.mock
import warnings

from shared.paca.api import Paca
from tests.helpers.paca import (CONDUCTOR, DANA, DEVELOPER, HELPER, KEY, PROJECT, STATUS, TIME_LOGGING, TYPE, PacaCase,
                                task, uid)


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
        for ref in ('DEV-99', uid(599)):                  # commands/story.py takes a Story for deleted by this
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

    def test_what_the_account_of_the_key_may_do(self):
        on_project, on_task = f'project/{PROJECT}', f'project/{PROJECT}/task/{uid(108)}'
        self.server.refused_permissions = {('tasks:comment', on_task)}
        checks = [('tasks:write', None), ('tasks:comment', uid(108)), ('tasks:write', uid(108))]
        self.assertEqual(self.paca.are_allowed(checks), [True, False, True])
        self.assertEqual(self.server.permission_checks,
                         [[('tasks:write', on_project), ('tasks:comment', on_task), ('tasks:write', on_task)]])
        for allowed in ([True, False], [True, False, 'yes'], None):
            self.server.instead = (200, {'success': True, 'data': {'allowed': allowed}})
            self.assertEqual(self.fails(self.paca.are_allowed, checks).status, 0)
        self.server.instead = (502, b'away')
        self.assertEqual(str(self.fails(self.paca.are_allowed, checks)), 'paca 502: away')      # it was no write
        self.assertEqual(self.server.writes, [])

    def test_unassigned_tasks_of_a_reporter(self):
        for index, reporter in ((4, HELPER), (1, HELPER), (9, HELPER), (3, HELPER), (0, DANA)):
            self.server.tasks[index]['reporter_id'] = reporter      # of these only DEV-11 fits in all
        self.assertEqual(self.paca.unassigned_task_ids(STATUS['Todo'], HELPER, TYPE['Bug']), [uid(111)])
        self.assertEqual(self.paca.unassigned_task_ids(STATUS['Todo'], HELPER, TYPE['Story']), [])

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

    def test_numbers_in_custom_fields_change_nothing_else_and_need_no_version(self):
        before = self.server.tasks[1]
        before['custom_fields'] = {'risk': 'high', 'cost': 1}
        changed = dict(before, version=999, assignee_ids=[HELPER],
                       custom_fields={'risk': 'low', 'cost': 1, 'result': None})
        self.server.meanwhile = lambda: self.server.tasks.__setitem__(1, dict(changed))      # by a person, just before
        self.paca.set_custom_fields(uid(108), {'cost': 4.72, 'minutes': 50})
        self.assertEqual(self.sent(), [
            ('PATCH', f'/tasks/{uid(108)}', {'custom_fields': {'cost': 4.72, 'minutes': 50}}, None)])
        self.assertEqual(self.server.seen, [])      # nothing is read
        self.assertEqual(self.server.tasks[1], {
            **changed, 'version': 1000, 'custom_fields': {'risk': 'low', 'cost': 4.72, 'result': None, 'minutes': 50}})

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

    def test_time_is_logged_with_one_request(self):
        self.paca.log_time(uid(109), '2026-12-30', 50, 'From the start to the merge')
        self.assertEqual(self.sent(), [
            ('POST', f'{TIME_LOGGING}/tasks/{uid(109)}/time-logs',
             {'spent_date': '2026-12-30', 'minutes_spent': 50, 'note': 'From the start to the merge'}, None)])
        self.assertEqual(self.server.seen, [])      # nothing is read

    def test_a_plugin_that_is_not_there_is_told_from_what_the_plugin_refuses(self):
        log_time = self.paca.log_time, uid(109), '2026-12-30', 50, ''
        self.server.time_logging = False
        error = self.fails(*log_time)
        self.assertEqual((error.status, error.outcome, len(self.sent())), (404, 'no_plugin', 1))
        self.assertIn('Time Logging is not installed', str(error))
        for status, words, outcome in ((404, 'task not found', ''), (400, 'invalid request body', ''),
                                       (500, 'failed to create time log', 'unknown')):
            self.server.instead = (status, {'error': words})        # the plugin's own form
            error = self.fails(*log_time)
            self.assertEqual((error.status, error.outcome), (status, outcome))
            self.assertIn(words, str(error))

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
                with unittest.mock.patch('shared.paca.api.PACA_REQUEST_TIMEOUT_SECONDS', 0.5):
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
