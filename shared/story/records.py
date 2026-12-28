#!/usr/bin/env python3
"""Which Stories this machine works on, for commands/story.py, devloop-pr-watch and whatever hands Stories over: the
records in state/stories/, and in state/claims.json the list of the Stories that were handed over or opened. Library
only.

A Story is opened once. The list knows it by its key and its id on the board. One that was opened with the board
off has no such id (null), and only its key says which one it is.

A claim is `sending` (written before the message goes out), `delivered` (CAO has the message) or `accepted`
(the conductor opened the Story's record). Delivered is not started: only the record says that. A claim is
never removed once the Story has a record. Its id is in the message, so that a lost answer can be settled by
looking for the message, instead of by sending it twice.

A row with `about` is a notice: the conductor is told something about a Story that it works on already, such as
an answer. It goes the same way, up to `delivered`, and plays no part in which Story may start.
"""
import fcntl
import json
import os
import secrets
import sys
from contextlib import contextmanager
from enum import StrEnum

from shared.clock import time_text, utcnow
from shared.story.status import CLOSED
from shared.write_file import write_in_one_step


class ClaimState(StrEnum):
    SENDING = 'sending'             # written before the message goes out
    DELIVERED = 'delivered'         # CAO has the message
    ACCEPTED = 'accepted'           # the conductor opened the Story's record


class Refused(RuntimeError):
    """This Story must not start; the message says why."""


def now():
    return time_text(utcnow())


def records(cfg):
    """{key: record} of every Story of this machine. An unreadable record counts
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
        out[name[:-5]] = data
    return out


def open_stories(cfg):
    """The records of the Stories this machine has not finished."""
    return {key: data for key, data in records(cfg).items() if data.get('state') not in CLOSED}


def refuse_with_open_story(cfg):
    if stories := open_stories(cfg):
        sys.exit(f"REFUSED {', '.join(stories)} is not closed: run this command between two Stories\n"
                 'hint: close it first, with the kit and the settings from before the update')


def record_of(found, key, story_id):
    """The key under which a Story is among the records `found`, or None. The id on the board counts too: a Story
    has another key after the project's prefix was changed. Without an id there is only the key."""
    return key if key in found else next(
        (k for k, data in found.items() if story_id and data.get('story_id') == story_id), None)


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
        if not os.path.exists(self.path):
            return []
        with open(self.path) as fh:
            try:
                return json.load(fh)
            except ValueError as exc:
                raise Refused(f'state_corrupt:{self.path}:{exc}') from None

    def _write(self, rows):
        write_in_one_step(self.path, json.dumps(rows, indent=2, ensure_ascii=False))

    def given(self):
        """The claims of the Stories that were handed over and have no record yet."""
        return [claim for claim in self.all() if claim['state'] != ClaimState.ACCEPTED and not claim.get('about')
                and not has_record(self.cfg, claim['story'])]

    def notices(self):
        return [row for row in self.all() if row.get('about')]

    def busy(self):
        """The Stories that hold the one free place: the open ones, and those of given()."""
        return list(dict.fromkeys([*open_stories(self.cfg), *(row['story'] for row in self.given())]))

    def check(self, key, story_id):
        """Raise Refused unless this Story may be opened now."""
        rows = self.all()
        mine = next((row for row in rows if row['story'] == key and not row.get('about')), None)
        if mine and None not in (mine['story_id'], story_id) and mine['story_id'] != story_id:
            raise Refused(f"MISMATCH {key} was taken with the board id {mine['story_id']}, not {story_id}")
        record = record_of(records(self.cfg), key, story_id)
        if record:
            raise Refused(f'EXISTS {record}')
        busy = [k for k in self.busy() if k != key]
        if busy:
            raise Refused(f"ACTIVE {','.join(busy)}: one Story at a time")

    def put(self, key, story_id, state, about=None):
        """Write or update this Story's claim, or its notice about something, and return it."""
        rows = self.all()
        claim = next((r for r in rows if (r['story'], r.get('about')) == (key, about)), None)
        if not claim:
            claim = {'story': key, 'claim': secrets.token_hex(4), 'claimed_at': now()}
            if about:
                claim['about'] = about
            rows.append(claim)
        claim.update(story_id=story_id, state=state, updated_at=now())
        self._write(rows)
        return claim

    def delivered(self, sent):
        """CAO has the message of this claim. The Story may have been opened or refused since it was sent: then the
        list stays as it is."""
        rows = self.all()
        for claim in rows:
            if claim['state'] == ClaimState.SENDING and claim['claim'] == sent['claim']:
                claim.update(state=ClaimState.DELIVERED, updated_at=now())
                self._write(rows)

    def drop(self, key, about=None):
        """Forget a Story that was not opened, so that it may be handed over again, or its notice about something."""
        rows = self.all()
        left = [r for r in rows if (r['story'], r.get('about')) != (key, about)
                or not about and has_record(self.cfg, key)]
        if left != rows:
            self._write(left)
