#!/usr/bin/env python3
"""The clearing of the team's seven sessions just before the next Story starts: how far it is, whether it is safe,
what the conductor answered, and the clearing itself.

  devloop clearing saved ID [--stories KEY ...] [--notes]
                                     the conductor: what is worth keeping is on the board as these draft Stories
                                     and, with --notes, in the notes
  devloop clearing not-saved ID --why TEXT
                                     the conductor: it could not be saved. This clearing ends, nothing is cleared
  devloop clearing note TEXT         keep a standing instruction of the user (state/notes.md); a plan for later
                                     work is a draft Story on the board instead
  devloop clearing notes             print them, to be read again after a clearing. They are the user's words: the file
                                     is for its owner alone (0600), and nothing else prints, logs or sends them
  devloop clearing skip --by WHO     do not clear before the next Story; it holds for that one only
  devloop clearing status            that mark, and the last clearing

For whoever hands a Story over: read() shows the last clearing and the mark; ask() starts one and clear() goes on
with it, and both raise Waits when it is not safe now; use_skip() uses the mark up when the Story is handed over;
drop() forgets the last clearing when no Story waits for it.

state/clearing.json has the last clearing: `asked`, `saved`, `clearing`, and at the end `cleared` or `failed` with the
role of the agent and why, or `skipped` by the mark; `cleared` counts the sessions ("7/7"). For each role `sessions`
has a step and its time: `sending` the clear command, `empty` when the sign was seen, `cleared` when the agent has
named its role too. No text of a session is kept. A program that stopped goes on from there: while CAO's `last_active`
is still the one from before the command, that was never typed; after that it is not sent again.

The sign that a session was emptied is its status `idle`, which CAO reads from the screen of either program: a turn
that ended is `completed`. A command that was not carried out leaves the turn from before on the screen, and one that
went out as a text adds a turn. A session that was `idle` before shows no turn either way. The sign costs no turn of an
agent; a word to be forgotten would, in the long session before. CAO shows nothing of a program's own state. The role is
asked, because CAO only knows the profile that a session was started with. The id in the answer shows that it is new.

Seen in a trial through CAO, once for each program, with one agent that was `completed`: `/clear` through
`POST /terminals/<id>/input` emptied the session. The terminal kept its id, the agent had forgotten a word and knew its
role, and its inbox went on, with the old messages still `delivered`. The status was `idle` then, with Claude Code after
18 seconds of `processing`. Not tried: a session that works, asks a person or has a message waiting (safe() keeps these
out), and the conductor's own model.

Only read in CAO's source (with tmux as its backend), so assumed:
- The input route pastes the text and presses Enter at once, past the inbox, also into a session that works. With
  `refuse_if_waiting` it answers 409 to one that waits for a person. It sets `last_active`, which nothing else sets but
  a delivered message and a key sent through CAO.
- A ready status can be old: it stays until the next turn is seen. `output_generation` counts whatever the session
  prints, and both programs draw something at least once a second while they work. So a session is ready when its
  status says so and it printed nothing for QUIET seconds, longer than the 2 between CAO's paste and its Enter.
- What a person types in the tmux window or in CAO's web terminal goes past CAO: `last_active` stays, and so do a
  `completed` status and its `status_generation`, even while the agent works on it. `output_generation` moves, but the
  end of the conductor's own answer moves it too, so its value at the answer proves nothing. What shows such typing is
  output within the QUIET seconds and, when the agent has replied, last words that are not the answer.
- Not to be seen beforehand: a text that was typed more than QUIET seconds ago and not sent (it goes out with the
  command), a message interrupted before the agent wrote anything, and what is typed or delivered just before the
  command: after the last look, or when CAO has marked a message `delivered` and its text does not show yet.
- When CAO dies between its Enter and its note of `last_active`, a second command reaches a session that is empty.
- An inbox message is `pending` until it is typed into a ready session. CAO never sends a `failed` one again.
- `GET /terminals/<id>/output?mode=last` is what the agent wrote last, with the output of a last command.
- CAO puts its own memory, if any, before the first input after a start of its server: the command is a text then.
"""
import argparse
import fcntl
import json
import os
import re
import secrets
import sys
import time
from contextlib import contextmanager
from enum import StrEnum

from shared.team.clearing_state import RUNS, ClearingState
from shared.team.record import read_team
from shared.team.roles import OLD_NAMES, Provider, TeamRole
from shared.cao.api import READY, CaoError
from shared.story.records import now, open_stories
from commands.team import ROLE_ORDER
from shared.settings import load

# What differs between the programs: the command that empties a session.
CLEAR = {Provider.CLAUDE_CODE: '/clear', Provider.CODEX: '/clear'}
QUIET = 3       # seconds without output, before a session counts as ready: longer than the 2 of CAO, see above
# Seconds for a session to be empty, and for its answer. Under two times QUIET no session would ever count as ready, and
# the receiver reads no board while it waits.
WAIT = 120
QUESTION = ('This is the kit, which has just cleared your session; it is no task. Which role do you have in the team? '
            'Answer here, without a tool and without a message, in one line: {} and then the name of your role, '
            'exactly as your profile gives it.')


class SessionStep(StrEnum):
    """How far the clearing of one session is."""
    SENDING = 'sending'             # the command that empties it goes out
    EMPTY = 'empty'                 # the sign was seen
    CLEARED = 'cleared'             # and its agent has named its role


class Waits(RuntimeError):
    """Nothing is asked or cleared now; the message says why."""


def read(cfg):
    """{'clearing': the last one, 'skip': the mark}, each only when there is one."""
    try:
        with open(os.path.join(cfg['state_dir'], 'clearing.json')) as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


@contextmanager
def state(cfg):
    """The same under a lock, to be changed: it is written when the block ends without an error."""
    path = os.path.join(cfg['state_dir'], 'clearing.json')
    with open(os.path.join(cfg['state_dir'], '.clearing.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read(cfg)
        yield data
        with open(path + '.tmp', 'w') as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(path + '.tmp', path)


def change(cfg, **values):
    """Change the clearing that runs, and return it."""
    with state(cfg) as data:
        data['clearing'].update(values)
        return data['clearing']


# For whoever hands a Story over ---------------------------------------------------------
def safe(cfg, cao, printed=None):
    """'' when the seven sessions may be cleared now, else the first reason why not. Takes QUIET seconds: it looks at
    everything before and after them. `printed` is for clear(): it is filled for look()."""
    printed = {} if printed is None else printed
    for wait in (0, QUIET):
        time.sleep(wait)
        if load(cfg['kit']).get('paused'):      # read from the file each time, as the receiver does
            return 'the kit is paused'
        stories = open_stories(cfg)
        if stories:
            return f"{','.join(stories)} is not closed"
        team = (read_team(cfg) or {}).get('roles') or {}
        for role in ROLE_ORDER:
            reason = look(cao, role, team[role]['id'], printed) if role in team else f'{role} is not in state/team.json'
            if reason:
                return reason
    return ''


def look(cao, role, terminal, printed):
    """'' when nothing goes on in this session and nothing waits for it, else what. `printed` keeps for each role how
    much its session had printed at the first look."""
    try:                    # the inbox first: a message that is delivered after that makes the session work
        messages, seen = cao.inbox(terminal, limit=100), cao.terminal(terminal)
    except CaoError as exc:
        if exc.status != 404:
            raise
        return f'{role} is gone'
    later = set()           # whose newer message was delivered: an older one of theirs that failed is made up for
    for got in messages:
        if got['status'] == 'pending' or got['status'] == 'failed' and got['sender_id'] not in later:
            return f"{role} did not get message {got['id']} ({got['status']})"
        later.add(got['sender_id'])
    if seen['status'] not in READY:
        return f"{role} is {seen['status']}"
    if printed.setdefault(role, seen['output_generation']) != seen['output_generation']:
        return f'{role} is working'
    return ''


def ask(cfg, cao, story):
    """The clearing before this Story: the one that runs, or a new one. While it is `asked`, the conductor has to be
    told its id. Raises Waits when a new one is not safe."""
    with state(cfg) as data:
        row = data.get('clearing')
        if row and row['state'] in RUNS:
            row['story'] = story        # another Story may be the next one by now
            return row
    reason = safe(cfg, cao)
    if reason:
        raise Waits(reason)
    with state(cfg) as data:
        data['clearing'] = {'id': secrets.token_hex(4), 'story': story, 'state': ClearingState.ASKED, 'asked_at': now(),
                            'sessions': {}, 'cleared': f'0/{len(ROLE_ORDER)}'}
        return data['clearing']


def clear(cfg, cao):
    """Clears the seven sessions after the conductor's answer, or goes on with it, and returns the clearing: `cleared`,
    or `failed` with the `role` of the first agent that failed and `why`. Raises Waits when it is not safe to go on
    now, and the error of a CAO that cannot be reached: the next call goes on. It takes minutes."""
    row = read(cfg).get('clearing') or {}
    if row.get('state') not in (ClearingState.SAVED, ClearingState.CLEARING):
        raise Waits('the conductor has not answered')
    for role in ROLE_ORDER:             # the conductor first: a message is most likely to come to it
        if row['sessions'].get(role, {}).get('step') == SessionStep.CLEARED:
            continue
        printed = {}
        reason = safe(cfg, cao, printed)        # each time: the sessions before this one took a while
        if reason:
            raise Waits(reason)
        why = clear_one(cfg, cao, row, role, read_team(cfg)['roles'][role], printed)
        if why:
            return change(cfg, state=ClearingState.FAILED, role=role, why=why)
        step(cfg, row, role, SessionStep.CLEARED)
    return change(cfg, state=ClearingState.CLEARED)


def step(cfg, row, role, name, **values):
    """Keeps that a session is at this step now."""
    sessions = {**row['sessions'], role: {'step': name, 'at': now(), **values}}
    done = sum(session['step'] == SessionStep.CLEARED for session in sessions.values())
    row.update(change(cfg, state=ClearingState.CLEARING, sessions=sessions, cleared=f'{done}/{len(ROLE_ORDER)}'))


def clear_one(cfg, cao, row, role, agent, printed):
    """'' when this session was emptied and its agent named its role, else why not."""
    try:
        had = row['sessions'].get(role, {})
        if had.get('step') != SessionStep.EMPTY:
            active = cao.terminal(agent['id'])['last_active']
            if had.get('active') in (None, active):
                # Its answer has to be the last thing the conductor did: what came later was not saved.
                answer = re.compile(rf"^\W*SAVED {row['id']}\W*\Z", re.MULTILINE)
                if role == TeamRole.CONDUCTOR and not answer.search(cao.last_message(agent['id'])):
                    with state(cfg) as data:
                        del data['clearing']
                    raise Waits('the conductor did something after its answer: it has to be asked again')
                reason = look(cao, role, agent['id'], printed)      # once more: safe() looked at the others after it
                if reason:
                    raise Waits(reason)
                step(cfg, row, role, SessionStep.SENDING, active=active)
                cao.type_in(agent['id'], CLEAR[agent['provider']])
            if not ready(cao, agent['id'], lambda seen: seen['status'] == 'idle'):
                return f'no sign within {WAIT} seconds that the session was emptied'
            step(cfg, row, role, SessionStep.EMPTY)
        cao.type_in(agent['id'], QUESTION.format(row['id']))
        # The text of a profile from before the new names still gives the old one. DEV-236 takes this away.
        names = '|'.join([role, *(old for old, new in OLD_NAMES.items() if new == role)])
        answer = re.compile(rf"^\W*{row['id']}\s+({names})\W*$", re.MULTILINE | re.IGNORECASE)
        if not ready(cao, agent['id'], lambda seen: answer.search(cao.last_message(agent['id']))):
            return f'did not name its role within {WAIT} seconds'
    except CaoError as exc:
        if exc.status == 0:
            raise
        return f'CAO answered {exc.status}'     # not its text: that may quote the session
    return ''


def ready(cao, terminal, done):
    """Waits, WAIT seconds at most, until the session is ready and done() says yes to what CAO shows of it."""
    before = None
    for _ in range(WAIT // QUIET):
        seen = cao.terminal(terminal)
        if seen['status'] in READY and seen['output_generation'] == before and done(seen):
            return True
        before = seen['output_generation']
        time.sleep(QUIET)
    return False


def use_skip(cfg, story):
    """At the hand-over of a Story: the mark of `skip`, or None. It is gone then, and with it a clearing that runs.
    `skipped` stays for this Story, which may have to be handed over again."""
    with state(cfg) as data:
        if 'skip' in data:
            data['clearing'] = {'id': '-', 'story': story, 'state': ClearingState.SKIPPED,
                                'cleared': f'0/{len(ROLE_ORDER)}'}
        return data.pop('skip', None)


def drop(cfg):
    """No Story waits for the last clearing any more: the next Story gets one of its own."""
    if 'clearing' in read(cfg):
        with state(cfg) as data:
            data.pop('clearing', None)


# The commands ---------------------------------------------------------------------------
def answer_with(cfg, clearing_id, **values):
    with state(cfg) as data:
        row = data.get('clearing') or {}
        if (row.get('id'), row.get('state')) != (clearing_id, ClearingState.ASKED):
            sys.exit(f'REFUSED no clearing {clearing_id} waits for an answer')
        row.update(values)


def show(cfg):
    data = read(cfg)
    row, skip = data.get('clearing'), data.get('skip')
    if skip:
        print(f"SKIP by={skip['by']} at={skip['at']}: the sessions are not cleared before the next Story")
    if row:
        print(f"CLEARING {row['id']} story={row['story']} state={row['state']} cleared={row['cleared']}"
              + (f" role={row['role']} why={row['why']}" if row['state'] == ClearingState.FAILED else ''))
    if not data:
        print('NO_CLEARING')


def main(argv=None, cfg=None):
    """`cfg` is only passed by the tests."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    saved = sub.add_parser('saved')
    saved.add_argument('id')
    saved.add_argument('--stories', nargs='+', default=[])
    saved.add_argument('--notes', action='store_true')
    failed = sub.add_parser('not-saved')
    failed.add_argument('id')
    failed.add_argument('--why', required=True)
    sub.add_parser('note').add_argument('text')
    sub.add_parser('notes')
    sub.add_parser('skip').add_argument('--by', required=True)
    sub.add_parser('status')
    args = ap.parse_args(argv)
    cfg = cfg or load()
    os.makedirs(cfg['state_dir'], exist_ok=True)
    notes = os.path.join(cfg['state_dir'], 'notes.md')
    if args.cmd == 'saved':
        answer_with(cfg, args.id, state=ClearingState.SAVED, stories=args.stories, notes=args.notes)
        print(f"SAVED {args.id} stories={','.join(args.stories) or 'none'} notes={'yes' if args.notes else 'no'}\n"
              f'Do nothing more and end your turn with this line: SAVED {args.id}')
    elif args.cmd == 'not-saved':
        answer_with(cfg, args.id, state=ClearingState.FAILED, role=TeamRole.CONDUCTOR, why=args.why)
        print(f'NOT_SAVED {args.id}: nothing is cleared')
    elif args.cmd == 'note':
        with open(os.open(notes, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), 'a') as fh:
            os.fchmod(fh.fileno(), 0o600)       # the file may have been put back with another mode
            fh.write(f"- {now()} {' '.join(args.text.split())}\n")
        print('NOTED')
    elif args.cmd == 'notes':
        if not os.path.exists(notes):
            sys.exit('NO_NOTES')
        with open(notes) as fh:
            print(fh.read().strip())
    elif args.cmd == 'skip':
        with state(cfg) as data:
            data['skip'] = {'by': args.by, 'at': now()}
        show(cfg)
    else:
        show(cfg)
