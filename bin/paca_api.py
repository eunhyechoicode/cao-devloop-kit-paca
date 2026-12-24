#!/usr/bin/env python3
"""A client for one Paca project (https://github.com/Paca-AI/paca), with the key of a service
account (never printed). So far it only reads. Library only.

Statuses and types go in and come out by name, members by their member id: Paca gives a service
account no user name, and two members may have the same display name. Every call that takes a task
takes its key or its id.

Written from the source of the Paca release in `paca.version` (v0.24.0). Nothing here was proven
on a real server. What it assumes, each with a test in tests/test_paca_api.py:

 1. An answer is {"success": true, "data": {...}}; an error has an HTTP status of 400 or more, and
    Retry-After is in seconds.
 2. A list is data.items, with data.next_cursor as long as more follows; page_size may be 100.
 3. The task list takes ids joined by commas in status_ids, assignee_ids and task_type_ids, and a
    task has to match all three. An empty filter is no filter: every task comes back.
 4. parent_task_id lists the direct subtasks only.
 5. assignee_ids and a comment's actor_id are member ids, not account ids.
 6. A `blocks` link goes from the task that blocks (source) to the blocked one (target). A task's
    links hold both directions; linked_task is the other task. One that the key may not read comes
    without number and status.
 7. Comments are the activities of type "comment"; actor_id is missing when the account is gone.
 8. The project carries its prefix as task_id_prefix. A task may have no status and no type.
 9. Two statuses or types of a project may have the same name.
"""
import http.client
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from workplace import UUID

TIMEOUT = 20      # seconds, for one request
PAGE_SIZE = 100   # the most that every list accepts


class PacaError(RuntimeError):
    def __init__(self, status, detail, retry_after=None):
        super().__init__(f'paca {status}: {detail}')
        self.status = status
        self.retry_after = retry_after


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None   # never carry the key to another address


def read_key(path):
    try:
        with open(path, encoding='ascii', errors='replace') as fh:
            if os.fstat(fh.fileno()).st_mode & 0o077:
                raise PacaError(0, f'{path} is open to group or others; it needs mode 0600')
            key = fh.read().strip()
    except OSError as exc:
        raise PacaError(0, f'cannot read {path}: {exc.strerror}') from None
    # Anything else would end up in the text of http.client's own error.
    if not re.fullmatch(r'[!-~]+', key):
        raise PacaError(0, f'{path} does not hold one key')
    return key


class Paca:
    def __init__(self, cfg):
        self.paca = cfg['paca']
        empty = [f'paca.{k}' for k in ('url', 'project_id', 'key_file', 'task_prefix') if not self.paca[k]]
        if empty:
            raise PacaError(0, f"not set: {', '.join(empty)}")
        self.base = f"{self.paca['url'].rstrip('/')}/api/v1/projects/{self.paca['project_id']}"
        self._key = None
        self._prefix = None
        self._lists = {}
        self._open = urllib.request.build_opener(_NoRedirect).open

    def _call(self, method, path, **params):
        """The `data` of Paca's answer."""
        key = self._key = self._key or read_key(self.paca['key_file'])
        url = self.base + path + ('?' + urllib.parse.urlencode(params) if params else '')
        headers = {'Accept': 'application/json', 'X-API-Key': key}
        try:
            try:
                req = urllib.request.Request(url, method=method, headers=headers)
                with self._open(req, timeout=TIMEOUT) as resp:
                    answer = json.loads(resp.read())
            except urllib.error.HTTPError as exc:
                if exc.code == 401:
                    self._key = None   # a replaced key is read again on the next call
                wait = exc.headers.get('Retry-After') or ''
                detail = exc.read().decode(errors='replace').strip() or exc.reason
                raise PacaError(exc.code, detail.replace(key, '<key>')[:200],
                                int(wait) if wait.isdecimal() else None) from None
        except (OSError, http.client.HTTPException, ValueError) as exc:
            detail = f'{type(exc).__name__}: {getattr(exc, "reason", exc)}'
            raise PacaError(0, detail.replace(key, '<key>')[:200]) from None
        data = answer.get('data') if isinstance(answer, dict) and answer.get('success') is True else None
        if not isinstance(data, dict):
            raise PacaError(0, f'{method} {path}: this is not an answer of Paca')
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
    def _once(self, path):
        """A list of the project's own setup, read once in the life of this client."""
        if path not in self._lists:
            self._lists[path] = self._items(path)
        return self._lists[path]

    def statuses(self):
        return [{'id': x['id'], 'name': x['name']} for x in self._once('/task-statuses')]

    def types(self):
        return [{'id': x['id'], 'name': x['name']} for x in self._once('/task-types')]

    def fields(self):
        return [{'key': x['field_key'], 'name': x['display_name'], 'type': x['field_type']}
                for x in self._once('/custom-fields')]

    def members(self):
        """`kind` is human, agent or service_account."""
        return [{'id': x['id'], 'name': x['full_name'] or x['username'], 'kind': x['member_type']}
                for x in self._once('/members')]

    def task_prefix(self):
        """The project's prefix. The settings must have the same one: the kit writes keys with it."""
        if self._prefix is None:
            found = self._call('GET', '')['task_id_prefix']
            if found != self.paca['task_prefix']:
                raise PacaError(0, f"paca.task_prefix is {self.paca['task_prefix']!r}, the project's is {found!r}")
            self._prefix = found
        return self._prefix

    def _filter(self, what, rows, wanted, by='name'):
        """The wanted statuses, types or members as the value of a filter: never an empty one, which
        Paca would answer with every task."""
        if not wanted:
            raise PacaError(0, f'no {what} to look for')
        ids = []
        for value in wanted:
            found = [x['id'] for x in rows if x[by] == value]
            if len(found) != 1:
                has = ', '.join(x['name'] if by == 'name' else f"{x['name']} ({x['id']})" for x in rows)
                raise PacaError(0, f"the project has {len(found) or 'no'} {what} {value!r}; it has: {has}")
            ids += found
        return ','.join(ids)

    def _name(self, what, rows, wanted):
        """The name of a task's status or type, '' when the task has none."""
        if not wanted:
            return ''
        for x in rows:
            if x['id'] == wanted:
                return x['name']
        self._lists.clear()   # added since the lists were read: the next call reads them again
        raise PacaError(0, f'the project had no {what} {wanted} when this client read its lists')

    # Tasks ----------------------------------------------------------------------------
    def _task(self, raw):
        number = raw['task_number']
        return {'id': raw['id'], 'key': f'{self.task_prefix()}-{number}' if number else '', 'number': number,
                'title': raw['title'], 'importance': raw['importance'], 'assignees': raw['assignee_ids'],
                'type': self._name('type', self.types(), raw.get('task_type_id')),
                'status': self._name('status', self.statuses(), raw.get('status_id'))}

    def tasks(self, statuses, assignees, types):
        """The tasks in one of the statuses, assigned to one of the members, of one of the types."""
        rows = self._items('/tasks', status_ids=self._filter('status', self.statuses(), statuses),
                           assignee_ids=self._filter('member', self.members(), assignees, by='id'),
                           task_type_ids=self._filter('type', self.types(), types))
        return [self._task(x) for x in rows]

    def task(self, ref):
        if re.fullmatch(UUID, ref):
            return self._task(self._call('GET', f'/tasks/{ref}'))
        if not re.fullmatch(self.task_prefix() + '-[1-9][0-9]*', ref):
            raise PacaError(0, f'{ref!r} is no task id and no key such as {self.task_prefix()}-1')
        return self._task(self._call('GET', f"/tasks/by-number/{ref.rpartition('-')[2]}"))

    def _task_id(self, ref):
        return ref if re.fullmatch(UUID, ref) else self.task(ref)['id']

    def subtasks(self, ref):
        """The direct subtasks of a task."""
        return [self._task(x) for x in self._items('/tasks', parent_task_id=self._task_id(ref))]

    def blockers(self, ref):
        """The tasks that block a task, done or not. One that the key may not read has the key ''
        and the status '', so it never passes for a finished one."""
        task_id = self._task_id(ref)
        return [self._task(x['linked_task']) for x in self._items(f'/tasks/{task_id}/links')
                if x['link_type'] == 'blocks' and x['target_task_id'] == task_id]

    def comments(self, ref):
        """A task's comments, newest first. `author` is a member id, '' when the account is gone;
        `content` is what Paca stores: a list of BlockNote blocks, or {"text": ...}."""
        return [{'id': x['id'], 'author': x.get('actor_id') or '', 'author_name': x['actor_name'],
                 'content': x['content'], 'created_at': x['created_at']}
                for x in self._items(f'/tasks/{self._task_id(ref)}/activities')
                if x['activity_type'] == 'comment']
