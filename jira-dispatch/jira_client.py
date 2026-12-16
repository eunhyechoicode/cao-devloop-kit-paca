#!/usr/bin/env python3
"""Read-only Jira for the kit's own scripts (jira-dispatch, story.py, merge_gate.py). Library only.

It only ever sends GET requests. The Atlassian MCP server the conductor writes through has its
own token, and that token does not work here: this client needs a second, read-only one. The
kit never sees either: `jira.rest.headers_helper` names a program that prints the request
headers as JSON, for example {"Authorization": "Bearer ..."}.

Base address: https://api.atlassian.com/ex/jira/<cloud_id> when `jira.rest.cloud_id` is set
(tokens with scopes and service accounts need it), else https://<jira.site>.
"""
import json
import subprocess
import urllib.error
import urllib.parse
import urllib.request

from workplace import dotted


class JiraError(RuntimeError):
    def __init__(self, status, detail, retry_after=None):
        super().__init__(f'jira {status}: {detail}')
        self.status = status
        self.retry_after = retry_after


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None   # never carry the token to another host


def quote(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"') + '"'


def number_text(value):
    """A Jira number field as text: 100123.0 -> '100123'. Anything else that is empty -> ''."""
    if isinstance(value, bool) or value in (None, ''):
        return ''
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value)
    return str(value).strip()


class Jira:
    def __init__(self, cfg, timeout=20):
        self.cfg = cfg
        self.jira = cfg['jira']
        self.project = self.jira['project']
        cloud = dotted(cfg, 'jira.rest.cloud_id')
        site = self.jira['site'].split('://', 1)[-1].rstrip('/')
        self.base = f'https://api.atlassian.com/ex/jira/{cloud}' if cloud else f'https://{site}'
        self.timeout = timeout
        self.delegation_field = dotted(cfg, 'jira.fields.delegation_id') or ''
        self._headers = None
        self._open = urllib.request.build_opener(_NoRedirect).open

    def headers(self):
        if self._headers is None:
            helper = dotted(self.cfg, 'jira.rest.headers_helper')
            if not helper:
                raise JiraError(0, 'jira.rest.headers_helper is not set')
            try:
                res = subprocess.run([helper], capture_output=True, text=True, timeout=15)
                found = json.loads(res.stdout) if res.returncode == 0 else None
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                raise JiraError(0, f'headers_helper failed: {type(exc).__name__}') from None
            if not isinstance(found, dict) or not found:
                raise JiraError(0, 'headers_helper printed no headers')
            self._headers = {str(k): str(v) for k, v in found.items()}
        # Jira answers in the account's own language unless told otherwise, and status names are
        # compared by name.
        return dict(self._headers, **{'Accept': 'application/json', 'Accept-Language': 'en-US',
                                      'X-Force-Accept-Language': 'true'})

    def get(self, path, **params):
        url = self.base + path
        if params:
            url += '?' + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers=self.headers(), method='GET')
        try:
            with self._open(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                self._headers = None   # a rotated token is read again on the next call
            wait = exc.headers.get('Retry-After') if exc.headers else None
            detail = exc.read().decode(errors='replace')[:200]
            raise JiraError(exc.code, detail, int(wait) if wait and wait.isdigit() else None) from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise JiraError(0, f'{type(exc).__name__}: {getattr(exc, "reason", exc)}') from None

    # Stories --------------------------------------------------------------------------
    def _story_fields(self):
        return ','.join(x for x in ('summary', 'status', 'issuetype', 'project', self.delegation_field) if x)

    def _story(self, issue):
        fields = issue['fields']
        return {'key': issue['key'], 'id': str(issue['id']), 'summary': fields.get('summary') or '',
                'status': fields['status']['name'], 'type': fields['issuetype']['name'],
                'project': fields['project']['key'],
                'delegation_id': number_text(fields.get(self.delegation_field)) if self.delegation_field else ''}

    def search(self, jql, limit=100):
        rows, token = [], None
        while len(rows) < limit:
            params = {'jql': jql, 'fields': self._story_fields(), 'maxResults': 50}
            if token:
                params['nextPageToken'] = token
            page = self.get('/rest/api/3/search/jql', **params)
            rows += [self._story(x) for x in page.get('issues', [])]
            token = page.get('nextPageToken')
            if not token:
                break
        return rows

    def _stories(self, *status_keys):
        names = ', '.join(quote(self.jira['statuses'][k]) for k in status_keys)
        return (f"project = {quote(self.project)} AND issuetype = {quote(self.jira['story_type'])} "
                f'AND status in ({names})')

    def ready_stories(self):
        return self.search(self._stories('ready') + ' ORDER BY Rank ASC')

    def active_stories(self):
        return self.search(self._stories('in_progress', 'testing', 'review', 'blocked'))

    def same_delegation(self, delegation_id):
        number = self.delegation_field.rpartition('_')[2]
        return self.search(f"project = {quote(self.project)} AND issuetype = {quote(self.jira['story_type'])} "
                           f'AND cf[{number}] = {int(delegation_id)}')

    def story(self, key):
        """One Story read directly, not from the search index, so it is never stale."""
        return self._story(self.get(f'/rest/api/3/issue/{urllib.parse.quote(key)}', fields=self._story_fields()))

    def field(self, key, field_id):
        """One field's raw value (rich text comes back as Jira's document JSON)."""
        return self.get(f'/rest/api/3/issue/{urllib.parse.quote(key)}', fields=field_id)['fields'].get(field_id)

    def linked_work(self, key):
        """Every work item of this project linked to `key` with the configured link type, each
        read directly because a link carries no labels."""
        links = self.get(f'/rest/api/3/issue/{urllib.parse.quote(key)}', fields='issuelinks')['fields']
        wanted, out = self.jira['link_type'].lower(), []
        for link in links.get('issuelinks') or []:
            other = link.get('inwardIssue') or link.get('outwardIssue')
            if not other or link['type']['name'].lower() != wanted \
                    or not other['key'].startswith(self.project + '-'):
                continue
            if other['key'] in [x['key'] for x in out]:
                continue
            fields = self.get(f"/rest/api/3/issue/{urllib.parse.quote(other['key'])}",
                              fields='summary,status,issuetype,labels,assignee')['fields']
            out.append({'key': other['key'], 'type': fields['issuetype']['name'],
                        'status': fields['status']['name'], 'labels': fields.get('labels') or [],
                        'summary': fields.get('summary') or '', 'assigned': bool(fields.get('assignee'))})
        return out

    # Project setup --------------------------------------------------------------------
    def work_types(self):
        """{work type name: [status names]} of the project."""
        data = self.get(f'/rest/api/3/project/{urllib.parse.quote(self.project)}/statuses')
        return {t['name']: [s['name'] for s in t['statuses']] for t in data}

    def link_types(self):
        return [t['name'] for t in self.get('/rest/api/3/issueLinkType')['issueLinkTypes']]

    def fields(self):
        return {f['id']: f['name'] for f in self.get('/rest/api/3/field')}
