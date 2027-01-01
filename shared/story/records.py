#!/usr/bin/env python3
"""The records of the Stories on this machine, state/stories/<KEY>.json: locks, reads and writes them, one or all. A
record is the kit's own file about a Story; the Story itself is a task on the Paca board. The Stories that were handed
over are in shared/story/claims.py. Library only.
"""
import fcntl
import json
import os
import sys
import time
from contextlib import contextmanager

from shared.clock import time_text, utcnow
from shared.connections import LOCK_RETRY_SECONDS
from shared.story.record_questions import work_snapshot
from shared.story.status import CLOSED
from shared.story.timing import NotMeasured
from shared.team.roles import OLD_NAMES
from shared.write_file import write_in_one_step


def now():
    return time_text(utcnow())


def records_dir(cfg):
    path = os.path.join(cfg['state_dir'], 'stories')
    os.makedirs(path, exist_ok=True)
    return path


def record_path(cfg, key):
    if not key or '/' in key or key.startswith('.'):
        sys.exit(f'bad story key {key!r}')
    return os.path.join(records_dir(cfg), f'{key}.json')


class RecordInUse(Exception):
    """Another command has the lock, for longer than the caller waits."""


@contextmanager
def file_locked(lock_path, wait_seconds):
    """Waits for the lock on this file; with `wait_seconds`, that long at most."""
    deadline = None if wait_seconds is None else time.monotonic() + wait_seconds
    with open(lock_path, 'w') as fh:
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | (0 if wait_seconds is None else fcntl.LOCK_NB))
                break
            except BlockingIOError:     # only with wait_seconds
                time.sleep(LOCK_RETRY_SECONDS)
                if time.monotonic() >= deadline:     # by the clock: on a loaded machine a sleep lasts longer
                    raise RecordInUse from None
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def records_locked(cfg, wait_seconds=None):
    """Only one command at a time works with the records. Waits for the lock; with `wait_seconds`, that long at most."""
    return file_locked(os.path.join(records_dir(cfg), '.lock'), wait_seconds)


def auto_merge_locked(cfg, wait_seconds=None):
    """Only one command at a time changes auto-merge on GitHub, and what is recorded or kept of it. Waits as
    records_locked() does. Who needs both locks takes this one second. Who has only this one never asks for the other,
    so that the two cannot wait for each other."""
    return file_locked(os.path.join(records_dir(cfg), '.auto-merge.lock'), wait_seconds)


def with_roles(table):
    """Called for each object of a record as soon as it is read: a record of an older kit has the name that an agent had
    then where its role belongs, as a key or behind `role` or `by`."""
    return {OLD_NAMES.get(key, key): OLD_NAMES.get(value, value) if key in ('role', 'by') else value
            for key, value in table.items()}


def read_record(cfg, key, must_exist=True):
    path = record_path(cfg, key)
    if not os.path.exists(path):
        if must_exist:
            sys.exit(f'NO_STORY {key}\nhint: run `devloop story open` first')
        return None
    with open(path) as fh:
        try:
            return json.load(fh, object_hook=with_roles)
        except ValueError as exc:
            sys.exit(f'state_corrupt:{path}:{exc}')


def write_record(cfg, data):
    write_in_one_step(record_path(cfg, data['story']), json.dumps(data, indent=2, ensure_ascii=False))


def add_to_history(data, event, **fields):
    data.setdefault('history', []).append({'at': now(), 'event': event, **fields})
    data['updated_at'] = now()


def not_recorded(why):
    """What a record has in place of a value that could not be read."""
    return {NotMeasured.NOT_RECORDED: why}


def unreadable_record(key):
    """What records() has in place of a file that it cannot read."""
    return {'story': key, 'state': 'unreadable'}


def records(cfg):
    """{key: record} of every Story of this machine. An unreadable record counts
    as unfinished, so a damaged file can never start a second Story."""
    out, folder = {}, os.path.join(cfg['state_dir'], 'stories')
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.endswith('.json'):
            continue
        try:
            with open(os.path.join(folder, name)) as fh:
                data = json.load(fh, object_hook=with_roles)
        except (OSError, ValueError):
            data = unreadable_record(name[:-5])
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


def write_auto_merge(cfg, key, head, why=None):
    """Called by commands/gate/auto_merge.py once GitHub's auto-merge is on for this head (None: it is off). `why` is
    the decision for which --guard turned it off: `next` shows it, and devloop-pr-watch tells it. Like the next two it
    takes no lock: the gate has it for its whole run."""
    data = read_record(cfg, key)
    if (data.get('armed') or {}).get('head') == head:
        return   # known already (or off, and known to be off)
    if head:
        data['armed'] = {'head': head, 'at': now(), 'tasks': work_snapshot(data)}
        data['pr_head'] = head
        data.pop('turned_off', None)
    else:
        armed = data.pop('armed', None)
        if why:
            data['turned_off'] = {'head': armed['head'], 'at': now(), 'why': why}
    add_to_history(data, 'armed' if head else 'disarmed', head=head)
    write_record(cfg, data)


def write_auto_merge_off_by_person(cfg, key, head):
    """Called by commands/gate/auto_merge.py when GitHub shows auto-merge off although the gate had switched it on
    and did not switch it off: a person stopped this head. Only their word starts it again
    (`resume --merge-allowed`)."""
    data = read_record(cfg, key)
    armed = data.pop('armed', None)
    if not armed:
        return
    if armed.get('head') == head:
        data['auto_merge_off'] = {'head': head, 'at': now()}
    add_to_history(data, 'switched-off', head=head)
    write_record(cfg, data)


def write_gate_wait(cfg, key):
    """The gate said WAIT: devloop-pr-watch wakes the conductor once more when the pull request is ready."""
    data = read_record(cfg, key)
    data['gate_wait'] = now()
    write_record(cfg, data)
