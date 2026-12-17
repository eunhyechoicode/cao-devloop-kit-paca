#!/usr/bin/env python3
"""Which delegated Stories this machine has taken, in state/dispatch/claims.json. Library only.

One delegation runs once: the pair (Jira site, Delegation ID) is unique here, whatever Jira's
search index shows at the moment and whichever way the Story arrived (jira-dispatch, or a key
given to the conductor by hand). Without a Delegation ID the AI Story itself is the key.

A claim is `sending` (written before the message goes out), `delivered` (CAO has the message) or
`accepted` (the conductor opened its Story record). Delivered is not started: only the record
in state/stories/ says that. Claims are never removed once work has started.
"""
import fcntl
import json
import os
import secrets
import time
from contextlib import contextmanager

CLOSED = ('merged', 'abandoned')


class Refused(RuntimeError):
    """This Story must not start; the message says why."""


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def site_of(cfg):
    site = ((cfg.get('jira') or {}).get('site') or '').strip().lower().rstrip('/')
    return site.split('://', 1)[-1]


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
    def __init__(self, cfg):
        self.cfg = cfg
        self.site = site_of(cfg)
        self.dir = os.path.join(cfg['state_dir'], 'dispatch')
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, 'claims.json')

    @contextmanager
    def locked(self):
        with open(os.path.join(self.dir, '.claims.lock'), 'w') as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            yield

    def all(self):
        if not os.path.exists(self.path):
            return []
        with open(self.path) as fh:
            try:
                return json.load(fh)
            except ValueError as exc:
                raise Refused(f'state_corrupt:{self.path}:{exc}') from None

    def _write(self, rows):
        tmp = self.path + '.tmp'
        with open(tmp, 'w') as fh:
            json.dump(rows, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path)

    def get(self, story_key):
        return next((c for c in self.all() if c['site'] == self.site and c['story'] == story_key), None)

    def by_delegation(self, delegation_id):
        return next((c for c in self.all() if delegation_id and c['site'] == self.site
                     and c['delegation_id'] == str(delegation_id)), None)

    def outstanding(self):
        """Claims whose Story the conductor has not opened yet. They hold the one free place."""
        return [c for c in self.all() if c['site'] == self.site and not has_record(self.cfg, c['story'])
                and c['state'] != 'accepted']

    def check(self, story_key, story_id, delegation_id):
        """Raise Refused unless this Story may be taken now. Call it inside locked()."""
        same = self.by_delegation(delegation_id)
        if same and same['story'] != story_key:
            raise Refused(f"DUPLICATE delegation_id={delegation_id} already belongs to {same['story']}")
        mine = self.get(story_key)
        if mine and story_id and mine.get('story_id') and str(mine['story_id']) != str(story_id):
            raise Refused(f"MISMATCH {story_key} was taken as Jira id {mine['story_id']}, not {story_id}")
        if mine and str(mine.get('delegation_id') or '') != str(delegation_id or ''):
            raise Refused(f"MISMATCH {story_key} was taken for delegation_id={mine.get('delegation_id')}")
        if has_record(self.cfg, story_key):
            raise Refused(f'EXISTS {story_key}')
        busy = [k for k in open_stories(self.cfg) if k != story_key]
        busy += [c['story'] for c in self.outstanding() if c['story'] != story_key]
        if busy:
            raise Refused(f"ACTIVE {','.join(dict.fromkeys(busy))}: one Story at a time")

    def put(self, story_key, story_id, delegation_id, state, **extra):
        """Write or update this Story's claim. Call it inside locked()."""
        rows = self.all()
        row = next((c for c in rows if c['site'] == self.site and c['story'] == story_key), None)
        if not row:
            row = {'site': self.site, 'story': story_key, 'claim': secrets.token_hex(4),
                   'claimed_at': now(), 'attempts': 0}
            rows.append(row)
        row.update(story_id=str(story_id or '') or row.get('story_id', ''),
                   delegation_id=str(delegation_id or ''), state=state, updated_at=now(), **extra)
        self._write(rows)
        return row

    def drop(self, story_key):
        """Forget a claim that never became work. Refused once the Story has a record."""
        if has_record(self.cfg, story_key):
            raise Refused(f'STARTED {story_key} has a Story record; its claim stays')
        rows = self.all()
        left = [c for c in rows if not (c['site'] == self.site and c['story'] == story_key)]
        if len(left) == len(rows):
            return False
        self._write(left)
        return True
