#!/usr/bin/env python3
"""A tiny client for the CAO server API, with the server's bearer token (never printed).

Used by commands/team.py and devloop-pr-watch. Library only.
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from enum import StrEnum

from shared.cao.token import cao_token
from shared.connections import CAO_REQUEST_TIMEOUT_SECONDS
from shared.settings import dotted


class TerminalStatus(StrEnum):
    """CAO's words for the status of a terminal. CAO may send one that is not here: compare with the members, and never
    call the enum with a word from CAO, which raises then."""
    IDLE = 'idle'
    PROCESSING = 'processing'
    COMPLETED = 'completed'
    WAITING_USER_ANSWER = 'waiting_user_answer'     # it shows a prompt that only a person can answer
    ERROR = 'error'
    UNKNOWN = 'unknown'


READY = (TerminalStatus.IDLE, TerminalStatus.COMPLETED)     # the terminal is ready for input


class CaoError(RuntimeError):
    def __init__(self, status, detail):
        super().__init__(f'cao {status}: {detail}')
        self.status = status
        self.detail = detail


class Cao:
    def __init__(self, cfg, timeout=CAO_REQUEST_TIMEOUT_SECONDS):
        self.base = (dotted(cfg, 'cao.api') or 'http://127.0.0.1:9889').rstrip('/')
        self.token = cao_token(cfg)
        self.timeout = timeout

    def _call(self, method, path, params=None, body=None, timeout=None):
        url = self.base + path
        if params:
            url += ('&' if '?' in url else '?') + urllib.parse.urlencode(
                {k: v for k, v in params.items() if v is not None})
        data = None
        headers = {'Accept': 'application/json'}
        if self.token:
            headers['Authorization'] = f'Bearer {self.token}'
        if body is not None:
            data = json.dumps(body).encode()
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors='replace')[:300]
            raise CaoError(exc.code, detail) from None
        except urllib.error.URLError as exc:
            raise CaoError(0, str(exc.reason)) from None

    def get(self, path, **params):
        return self._call('GET', path, params)

    def post(self, path, params=None, body=None, timeout=None):
        return self._call('POST', path, params, body, timeout)

    def patch(self, path, body):
        return self._call('PATCH', path, None, body)

    # Convenience wrappers -------------------------------------------------------------
    def session_terminals(self, session):
        """Terminals of one session, or [] when the session does not exist."""
        try:
            data = self.get(f'/sessions/{session}/terminals')
        except CaoError as exc:
            if exc.status == 404:
                return []
            raise
        return data if isinstance(data, list) else data.get('terminals', [])

    def terminal(self, terminal_id):
        return self.get(f'/terminals/{terminal_id}')

    def inbox(self, terminal_id, limit=50, sender_id=None):
        """Newest-first messages received by terminal_id."""
        data = self.get(f'/terminals/{terminal_id}/inbox/messages', limit=limit, order='desc',
                        sender_id=sender_id)
        return data if isinstance(data, list) else data.get('messages', [])

    def last_message(self, terminal_id):
        """What the agent of a terminal wrote last."""
        return self.get(f'/terminals/{terminal_id}/output', mode='last')['output']

    def type_in(self, terminal_id, text):
        """Type a text into a terminal at once, past its inbox. Refused (409) while it waits for a person."""
        return self.post(f'/terminals/{terminal_id}/input', params={'message': text, 'refuse_if_waiting': 'true'})

    def deliver(self, receiver_id, sender_id, message):
        """Store a message in a terminal's inbox; True only on an explicit success answer."""
        answer = self.post(f'/terminals/{receiver_id}/inbox/messages',
                           params={'sender_id': sender_id, 'message': message})
        return isinstance(answer, dict) and answer.get('success') is True, answer
