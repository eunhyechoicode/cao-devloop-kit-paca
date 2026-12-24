#!/usr/bin/env python3
"""Which Stories this machine works on, for story.py, pr-watch and whatever hands Stories over: the records in
state/stories/, and in state/claims.json the list of the Stories that were handed over or opened. Library only.

A Story is opened once. The list knows it by its key and its id on the board, and both have to fit: a project
can change its prefix, and another one can use that prefix after it.

A claim is `sending` (written before the message goes out), `delivered` (CAO has the message) or `accepted`
(the conductor opened the Story's record). Delivered is not started: only the record says that. A claim is
never removed once the Story has a record.
"""
import fcntl
import json
import os
import sys
import time
from contextlib import contextmanager

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from flow import CLOSED  # noqa: E402


class Refused(RuntimeError):
    """This Story must not start; the message says why."""


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def open_stories(cfg):
    """{key: record} of every Story this machine has not finished. An unreadable record counts
    as unfinished, so a damaged file can never start a second Story."""
    out, folder = {}, os.path.join(cfg['state_dir'], 'stories')
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.endswith('.json'):
            continue
        try:
            with open(os.path.join(folder, name)) as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {'story': name[:-5], 'state': 'unreadable'}
        if data.get('state') not in CLOSED:
            out[name[:-5]] = data
    return out


def has_record(cfg, key):
    return os.path.exists(os.path.join(cfg['state_dir'], 'stories', f'{key}.json'))


class Claims:
    """The list. Read, decide and write inside one locked()."""

    def __init__(self, cfg):
        self.cfg, self.dir = cfg, cfg['state_dir']
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, 'claims.json')

    @contextmanager
    def locked(self):
        with open(os.path.join(self.dir, '.claims.lock'), 'w') as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            yield

    def all(self):
        """Every claim. Until this list is first written, those of the list before it, which stays as it is."""
        for path in (self.path, os.path.join(self.dir, 'dispatch', 'claims.json')):
            if os.path.exists(path):
                with open(path) as fh:
                    try:
                        return json.load(fh)
                    except ValueError as exc:
                        raise Refused(f'state_corrupt:{path}:{exc}') from None
        return []

    def _write(self, rows):
        tmp = self.path + '.tmp'
        with open(tmp, 'w') as fh:
            json.dump(rows, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path)

    def check(self, key, story_id):
        """Raise Refused unless this Story may be opened now."""
        rows = self.all()
        for row in rows:
            if row['story_id'] and (row['story'] == key) != (row['story_id'] == story_id):
                raise Refused(f"MISMATCH {key} has the id {story_id}: {row['story']} was taken as {row['story_id']}")
        if has_record(self.cfg, key):
            raise Refused(f'EXISTS {key}')
        # A Story that was handed over and has no record yet holds the one free place too.
        busy = [*open_stories(self.cfg), *(row['story'] for row in rows if row['state'] != 'accepted'
                                           and not has_record(self.cfg, row['story']))]
        busy = [k for k in dict.fromkeys(busy) if k != key]
        if busy:
            raise Refused(f"ACTIVE {','.join(busy)}: one Story at a time")

    def put(self, key, story_id, state):
        """Write or update this Story's claim."""
        rows = self.all()
        row = next((r for r in rows if r['story'] == key), None)
        if not row:
            row = {'story': key, 'claimed_at': now()}
            rows.append(row)
        row.update(story_id=story_id, state=state, updated_at=now())
        self._write(rows)

    def drop(self, key):
        """Forget a Story that was not opened, so that it may be handed over again."""
        rows = self.all()
        left = [r for r in rows if r['story'] != key or has_record(self.cfg, key)]
        if left != rows:
            self._write(left)
