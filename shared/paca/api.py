#!/usr/bin/env python3
"""A client for one Paca project (https://github.com/Paca-AI/paca), with the key of a service
account (never printed). It reads, and it writes five things only: a task's status, a task's
assignees (or both in one request), numbers in custom fields of a task, a comment, and time that was
spent on a task, with Paca's plugin Time Logging. The link of a pull request to a task is in
shared/paca/git_integration.py. Library only.

Statuses and types go in and come out by name, members by their member id: Paca gives a service
account no user name, and two members may have the same display name. Every call that takes a `ref`
takes a task's key or its id.

A write of a status or of assignees names the status and the assignees that the caller expects, and the
version if the caller has read the task before; it is refused when the task is not like that. For a task
that comes without a version this holds only for the moment of the read. A write of custom fields expects
nothing, as it changes nothing but these (21). The client sends no write twice and
undoes nothing: a caller that needs two writes handles the case that only the first one went through.

Written from the source of the one supported Paca release (PACA_VERSION in shared/settings.py). A trial
by hand on a real server of that release did the reads and the writes of a status, of assignees and of a
comment, and confirmed 5 and the empty status filter of 3. It did not try the version check (11), a list
of more than one page (2) or the write of custom fields (21). What was tried of the write of time is in 22.
What the client assumes, each with a test in tests/shared/paca/:

 1. An answer is {"success": true, "data": {...}}, but for 19 and 20; an error has an HTTP status of 400 or more.
 2. A list is data.items, with data.next_cursor as long as more follows; page_size may be 100.
 3. The task list takes ids joined by commas in status_ids, assignee_ids and task_type_ids, and a
    task has to match all three. An empty filter is no filter: every task comes back.
 4. parent_task_id lists the direct subtasks only; a subtask has its parent's id in the same field.
 5. assignee_ids and a comment's actor_id are member ids, not account ids.
 6. A `blocks` link goes from the task that blocks (source) to the blocked one (target). A task's
    links hold both directions; linked_task is the other task. One that the key may not read comes
    without number and status.
 7. Comments are the activities of type "comment", the newest first; actor_id is missing when the
    account is gone.
 8. The project carries its prefix as task_id_prefix. A task may have no status and no type.
 9. Two statuses or types of a project may have the same name.
10. PATCH tasks/<id> changes only the fields it is sent, but for one: assignee_ids also switches the
    task's assignment_mode from auto to manual. It replaces all assignees; an empty list clears them.
11. A task has a `version`, which every change of the task raises, also one of its assignees. A PATCH
    with If-Match: "<version>" is done only at that version; else the answer is 412 and nothing is
    changed.
12. POST tasks/<id>/activities/comments takes {"content": {"text": ...}}, keeps that as it is and
    answers with the new comment, its id included.
13. A write that is answered with 400 to 499 was not done. After any other answer that is not Paca's
    success it may have been.
14. A task that the project does not have, or no longer has, is answered with 404 and the error_code
    TASK_NOT_FOUND, by its number and by its id. One that the key may not read is answered with 403.
15. GET /api/v1/version, outside the project, needs no key. `current` is the tag of the release, as
    v0.24.0; a build that was given no tag says "dev". (Read in the source, not tried.)
16. A member has the names of its roles in this project in `roles`, and the id of its account in agent_id,
    service_account_id or user_id, by its kind. (Read in the source, not tried.)
17. A task has the member id of its reporter in reporter_id, and its description as a list of BlockNote blocks, not
    as Markdown. Either is missing when the task has none. (Read in the source, not tried.)
18. A PATCH with status_id and assignee_ids changes both or neither, and is one change for the version. (Read in the
    source, not tried.)
19. GET git/repositories needs git:read, else the answer is 403. Its data is a plain list of all linked repositories,
    without items and pages. Each has an id, its host (github.com) and its full_path, owner/name, in which upper and
    lower case are the same. (Read in the source, not tried.)
20. POST tasks/<id>/git/change-requests takes {"repository_id": ..., "number": "<number>"} and needs tasks:write on the
    task and git:read. Paca asks GitHub for the pull request first. The answer is 204 without a body, also when the
    pull request is linked to the task already. (Read in the source, not tried.)
21. A PATCH with custom_fields, {field key: value}, is merged key by key: the task's other custom fields, its status and
    its assignees stay; its version and its time of update change. A null is stored as null. Paca compares neither the
    key nor the value with the project's fields. Without If-Match the write is done at whatever version the task has.
    The type of a field for numbers is "number". (Read in the source, not tried.)
22. POST /api/v1/plugins/com.paca.time-logging/projects/<id>/tasks/<id>/time-logs takes {"spent_date": "YYYY-MM-DD",
    "minutes_spent": ..., "note": ...}, with whole minutes of at least 1, and logs them for the member whose key it is.
    (Tried on a throwaway Paca, as the Story DEV-408 says, with a key that may read projects and read and write tasks.)
    Paca hands the request to the plugin when that is installed and switched on, which holds for all projects. Else the
    answer is 404 with the error_code PLUGIN_NOT_FOUND. The plugin's own errors have no error_code: 404 for a task that
    the project does not have, 400 for wrong minutes, but 500 for a date that is none. Its success is 201 with the new
    entry. (Read in the source, not tried: Paca's, and that of the plugin's release 0.2.5, which is not part of Paca's.)
23. POST members/me/permissions/check takes {"checks": [{"action": ..., "resource": ...}, ...]}, 1 to 200 of them, and
    answers with {"allowed": [true, false, ...]} in their order, for the key that asks. It needs no permission and
    changes nothing. A resource is project/<project id> or project/<project id>/task/<task id>; a task is judged by what it
    is like now. (Read in the source, not tried.)
24. The task list takes member ids joined by commas in reporter_ids, and assignee_id=null for the tasks that are
    assigned to nobody, together with the filters of 3. (Read in the source, not tried.)
"""
import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from enum import StrEnum

from shared.connections import PACA_REQUEST_TIMEOUT_SECONDS
from shared.paca.key import read_key
from shared.settings import UUID

PAGE_SIZE = 100   # the most that every list accepts
TIME_LOGGING_PLUGIN = 'com.paca.time-logging'   # Paca's id of its plugin Time Logging


class WriteOutcome(StrEnum):
    """What became of a write that failed, when there is more to say than that it was not done."""
    CONFLICT = 'conflict'           # it was not done, because the task is not as the caller expected
    NO_PLUGIN = 'no_plugin'         # it was not done, because the plugin for it is not installed or is switched off
    UNKNOWN = 'unknown'             # it may have been done


class MemberType(StrEnum):
    """What a member of a project is, Paca's member_type."""
    HUMAN = 'human'
    AGENT = 'agent'
    SERVICE_ACCOUNT = 'service_account'


class PacaError(RuntimeError):
    """`outcome` says what became of a write: '' it was not done, else a WriteOutcome."""
    WORDS = {'': '', WriteOutcome.CONFLICT: 'nothing was changed: ', WriteOutcome.NO_PLUGIN: 'nothing was changed: ',
             WriteOutcome.UNKNOWN: 'the outcome of this write is unknown: '}

    def __init__(self, status, detail, outcome=''):
        super().__init__(f'paca {status}: {self.WORDS[outcome]}{detail}')
        self.status = status
        self.outcome = outcome


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None   # never carry the key to another address


class Paca:
    def __init__(self, cfg):
        self.paca = cfg['paca']
        empty = [f'paca.{k}' for k in ('url', 'project_id', 'key_file', 'task_prefix') if not self.paca[k]]
        if empty:
            raise PacaError(0, f"not set: {', '.join(empty)}")
        self.api = f"{self.paca['url'].rstrip('/')}/api/v1"
        self.base = f"{self.api}/projects/{self.paca['project_id']}"
        self._key = None
        self._open = urllib.request.build_opener(_NoRedirect).open

    def key(self):
        """The key of paca.key_file. It is read once, and again after Paca refused it."""
        try:
            self._key = self._key or read_key(self.paca['key_file'])
        except OSError as exc:
            raise PacaError(0, exc) from None
        return self._key

    def _call(self, method, path, body=None, version=None, base=None, data_type=dict, only_asks=False,
              **params):
        """The `data` of Paca's answer, a dict or, as data_type says, a list. With None the answer has to be a 204, which
        has no body. With a version, the request holds only for that one. `only_asks`: it changes nothing, whatever
        its method is."""
        key = self.key()
        url = (base or self.base) + path + ('?' + urllib.parse.urlencode(params) if params else '')
        headers = {'Accept': 'application/json', 'X-API-Key': key}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers['Content-Type'] = 'application/json'
        if version is not None:
            headers['If-Match'] = f'"{version}"'
        maybe_done = '' if method == 'GET' or only_asks else WriteOutcome.UNKNOWN
        try:
            req = urllib.request.Request(url, data=data, method=method, headers=headers)
            with self._open(req, timeout=PACA_REQUEST_TIMEOUT_SECONDS) as resp:
                if data_type is None and resp.status == 204:
                    return None
                answer = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                self._key = None   # a replaced key is read again on the next call
            with exc:   # left open, Python warns about it with the server's own words
                if exc.code == 412 and version is not None:
                    raise PacaError(412, 'the task has changed since it was read', WriteOutcome.CONFLICT) from None
                try:
                    detail = exc.read().decode(errors='replace').strip() or exc.reason
                except (OSError, http.client.HTTPException):
                    detail = exc.reason   # the status counts, also without the rest
            raise PacaError(exc.code, detail.replace(key, '<key>')[:200],
                            '' if 400 <= exc.code < 500 else maybe_done) from None
        except (OSError, http.client.HTTPException, ValueError) as exc:
            detail = f'{type(exc).__name__}: {getattr(exc, "reason", exc)}'
            # A URLError: no connection, or not all of the request was sent. All others come later.
            raise PacaError(0, detail.replace(key, '<key>')[:200],
                            '' if isinstance(exc, urllib.error.URLError) else maybe_done) from None
        data = answer.get('data') if isinstance(answer, dict) and answer.get('success') is True else None
        if data_type is None or not isinstance(data, data_type):
            raise PacaError(0, f'{method} {path}: this is not an answer of Paca', maybe_done)
        return data

    def _items(self, path, **params):
        """Every item of a list, from all its pages."""
        rows = []
        while True:
            page = self._call('GET', path, page_size=PAGE_SIZE, **params)
            if not isinstance(page.get('items'), list):
                raise PacaError(0, f'GET {path}: the answer holds no list')
            rows += page['items']
            if not page.get('next_cursor'):
                return rows
            params['cursor'] = page['next_cursor']

    # The project ----------------------------------------------------------------------
    def version(self):
        return self._call('GET', '/version', base=self.api)['current']

    def statuses(self):
        return [{'id': x['id'], 'name': x['name']} for x in self._items('/task-statuses')]

    def types(self):
        return [{'id': x['id'], 'name': x['name']} for x in self._items('/task-types')]

    def fields(self):
        return [{'key': x['field_key'], 'name': x['display_name'], 'type': x['field_type']}
                for x in self._items('/custom-fields')]

    def members(self):
        """`kind` is a MemberType; `account` is the id of the account behind the member;
        `roles` are the names of its roles in this project."""
        return [{'id': x['id'], 'name': x['full_name'] or x['username'], 'kind': x['member_type'],
                 'account': x.get('agent_id') or x.get('service_account_id') or x['user_id'],
                 'roles': [role['name'] for role in x['roles']]} for x in self._items('/members')]

    def prefix(self):
        return self._call('GET', '')['task_id_prefix']

    def are_allowed(self, checks):
        """Whether the account of the key may do each of `checks`, [(action, the id of a task, or None for the
        project)], as a list of True and False."""
        project, path = f"project/{self.paca['project_id']}", '/members/me/permissions/check'
        body = {'checks': [{'action': action, 'resource': f'{project}/task/{task_id}' if task_id else project}
                           for action, task_id in checks]}
        allowed = self._call('POST', path, body, only_asks=True).get('allowed')
        if not isinstance(allowed, list) or [type(x) for x in allowed] != [bool] * len(checks):
            raise PacaError(0, f'POST {path}: this is not an answer for each check')
        return allowed

    def task_prefix(self):
        """The project's prefix. The settings must have the same one: the kit writes keys with it."""
        found = self.prefix()
        if found != self.paca['task_prefix']:
            raise PacaError(0, f"paca.task_prefix is {self.paca['task_prefix']!r}, the project's is {found!r}")
        return found

    def _setup(self):
        """What _task needs of the project, as it is now: each public read asks for it once."""
        return self.task_prefix(), self.statuses(), self.types()

    def _ids(self, what, rows, wanted, by='name'):
        """The ids of the wanted statuses, types or members. The project has to have each one once."""
        ids = []
        for value in wanted:
            found = [x['id'] for x in rows if x[by] == value]
            if len(found) != 1:
                has = ', '.join(x['name'] if by == 'name' else f"{x['name']} ({x['id']})" for x in rows)
                raise PacaError(0, f"the project has {len(found) or 'no'} {what} {value!r}; it has: {has}")
            ids += found
        return ids

    def _filter(self, what, rows, wanted, by='name'):
        """The same as the value of a filter: never an empty one, which Paca would answer with every
        task."""
        ids = self._ids(what, rows, wanted, by)
        if not ids:
            raise PacaError(0, f'no {what} to look for')
        return ','.join(ids)

    def _name(self, what, rows, wanted):
        """The name of a task's status or type, '' when the task has none."""
        if not wanted:
            return ''
        for x in rows:
            if x['id'] == wanted:
                return x['name']
        raise PacaError(0, f'a task has the {what} {wanted}, which the project does not list')

    # Tasks ----------------------------------------------------------------------------
    def _task(self, raw, prefix, statuses, types):
        number = raw['task_number']
        return {'id': raw['id'], 'key': f'{prefix}-{number}' if number else '', 'number': number,
                'title': raw['title'], 'importance': raw['importance'], 'assignees': raw['assignee_ids'],
                'type': self._name('type', types, raw.get('task_type_id')),
                'status': self._name('status', statuses, raw.get('status_id')),
                'parent': raw.get('parent_task_id') or '', 'version': raw.get('version'),
                'reporter': raw.get('reporter_id') or '', 'description': raw.get('description')}

    def tasks(self, statuses, assignees, types):
        """The tasks in one of the statuses, assigned to one of the members, of one of the types."""
        setup = _, all_statuses, all_types = self._setup()
        rows = self._items('/tasks', status_ids=self._filter('status', all_statuses, statuses),
                           assignee_ids=self._filter('member', self.members(), assignees, by='id'),
                           task_type_ids=self._filter('type', all_types, types))
        return [self._task(x, *setup) for x in rows]

    def unassigned_task_ids(self, status, reporter, task_type):
        """The ids of the tasks in this status, of this reporter and type, that are assigned to nobody."""
        rows = self._items('/tasks', status_ids=self._filter('status', self.statuses(), [status]),
                           reporter_ids=self._filter('member', self.members(), [reporter], by='id'),
                           task_type_ids=self._filter('type', self.types(), [task_type]), assignee_id='null')
        return [x['id'] for x in rows]

    def _raw(self, ref, prefix):
        if re.fullmatch(UUID, ref):
            return self._call('GET', f'/tasks/{ref}')
        if not re.fullmatch(prefix + '-[1-9][0-9]*', ref):
            raise PacaError(0, f'{ref!r} is no task id and no key such as {prefix}-1')
        return self._call('GET', f"/tasks/by-number/{ref.rpartition('-')[2]}")

    def _task_id(self, ref, prefix):
        return ref if re.fullmatch(UUID, ref) else self._raw(ref, prefix)['id']

    def task(self, ref):
        setup = self._setup()
        return self._task(self._raw(ref, setup[0]), *setup)

    def subtasks(self, ref):
        """The direct subtasks of a task."""
        setup = self._setup()
        rows = self._items('/tasks', parent_task_id=self._task_id(ref, setup[0]))
        return [self._task(x, *setup) for x in rows]

    def blockers(self, ref):
        """The tasks that block a task, done or not. One that the key may not read has the key ''
        and the status '', so it never passes for a finished one."""
        setup = self._setup()
        return self._blockers(self._task_id(ref, setup[0]), setup)

    def _blockers(self, task_id, setup):
        return [self._task(x['linked_task'], *setup) for x in self._items(f'/tasks/{task_id}/links')
                if x['link_type'] == 'blocks' and x['target_task_id'] == task_id]

    def blockers_through(self, task_ids, done):
        """{task id: its blockers, as blockers() gives them} of these tasks and, in turn, of each blocker that has
        another status than `done` and that the key may read. One request for each task."""
        setup, out, left = self._setup(), {}, list(task_ids)
        while left:
            task_id = left.pop()
            if task_id not in out:
                out[task_id] = self._blockers(task_id, setup)
                left += [b['id'] for b in out[task_id] if b['key'] and b['status'] != done]
        return out

    def comments(self, ref):
        """A task's comments, newest first. `author` is a member id, '' when the account is gone;
        `content` is what Paca stores: a list of BlockNote blocks, or {"text": ...}."""
        return [{'id': x['id'], 'author': x.get('actor_id') or '', 'author_name': x['actor_name'],
                 'content': x['content'], 'created_at': x['created_at']}
                for x in self._items(f'/tasks/{self._task_id(ref, self.task_prefix())}/activities')
                if x['activity_type'] == 'comment']

    # Writes ---------------------------------------------------------------------------
    def set_status(self, ref, status, expected_status, expected_assignees, version=None):
        """Gives a task another status, if it is as the caller expects."""
        statuses = self.statuses()
        new = self._ids('status', statuses, [status])[0]
        self._change(ref, {'status_id': new}, statuses, self.members(), expected_status, expected_assignees, version)

    def set_assignees(self, ref, assignees, expected_status, expected_assignees, version=None):
        """Replaces all assignees of a task, if it is as the caller expects."""
        members = self.members()
        new = self._new_assignees(members, assignees)
        self._change(ref, {'assignee_ids': new}, self.statuses(), members, expected_status, expected_assignees, version)

    def set_status_and_assignees(self, ref, status, assignees, expected_status, expected_assignees, version):
        """Both in one request, for a task that the caller has read at this version."""
        statuses, members = self.statuses(), self.members()
        new = {'status_id': self._ids('status', statuses, [status])[0],
               'assignee_ids': self._new_assignees(members, assignees)}
        self._change(ref, new, statuses, members, expected_status, expected_assignees, version)

    def _new_assignees(self, members, assignees):
        new = set(self._ids('member', members, assignees, by='id'))
        if not new:
            raise PacaError(0, 'no new assignee: an empty list would clear them')
        return new

    def _change(self, ref, new, statuses, members, expected_status, expected_assignees, version):
        """Sends the new values, {field: value}, that the task does not have yet, if the task, read now, has the
        expected status and assignees (none: an empty list), and the version unless that is None."""
        expected = {'status_id': self._ids('status', statuses, [expected_status])[0],
                    'assignee_ids': set(self._ids('member', members, expected_assignees, by='id'))}
        raw = self._raw(ref, self.task_prefix())
        found = {'status_id': raw.get('status_id'), 'assignee_ids': set(raw['assignee_ids'])}
        if found != expected:
            names = {s['id']: s['name'] for s in statuses}
            names.update({m['id']: f"{m['name']} ({m['id']})" for m in members})

            def words(task):
                status = names.get(task['status_id'], task['status_id'])
                who = ', '.join(names.get(i, i) for i in sorted(task['assignee_ids'])) or 'nobody'
                return f'status {status!r}, assigned to {who}'
            raise PacaError(0, f'{ref} has {words(found)}; expected was {words(expected)}', WriteOutcome.CONFLICT)
        if version not in (None, raw.get('version')):
            raise PacaError(0, f'{ref} was changed by someone just now', WriteOutcome.CONFLICT)
        body = {field: sorted(value) if isinstance(value, set) else value for field, value in new.items()
                if found[field] != value}
        if body:
            self._call('PATCH', f"/tasks/{raw['id']}", body, raw.get('version'))

    def set_custom_fields(self, task_id, numbers):
        """Writes these numbers, {field key: number}, into custom fields of a task, whatever the task's state."""
        self._call('PATCH', f'/tasks/{task_id}', {'custom_fields': numbers})

    def add_comment(self, ref, text):
        """Adds a comment of plain text, whatever the task's state, and returns its id. An @name in it
        stays text: it notifies nobody."""
        task_id = self._task_id(ref, self.task_prefix())
        return self._call('POST', f'/tasks/{task_id}/activities/comments', {'content': {'text': text}})['id']

    def log_time(self, task_id, spent_date, minutes, note):
        """Logs whole minutes, at least 1, that the account of the key spent on a task on a day, "YYYY-MM-DD". Without
        the plugin Time Logging the outcome is NO_PLUGIN."""
        path = f"/plugins/{TIME_LOGGING_PLUGIN}/projects/{self.paca['project_id']}/tasks/{task_id}/time-logs"
        try:
            self._call('POST', path, {'spent_date': spent_date, 'minutes_spent': minutes, 'note': note}, base=self.api)
        except PacaError as exc:
            if exc.status == 404 and 'PLUGIN_NOT_FOUND' in str(exc):
                raise PacaError(404, 'the plugin Time Logging is not installed in Paca or is switched off',
                                WriteOutcome.NO_PLUGIN) from None
            raise
