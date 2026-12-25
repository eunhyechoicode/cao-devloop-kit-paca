#!/usr/bin/env python3
"""The clearing of the team's seven sessions just before the next Story starts: how far it is, whether it is safe,
what the conductor answered, and the clearing itself.

  clearing.py saved ID [--stories KEY ...] [--notes]
                                     the conductor: what is worth keeping is on the board as these draft Stories
                                     and, with --notes, in the notes
  clearing.py not-saved ID --why TEXT
                                     the conductor: it could not be saved. This clearing ends, nothing is cleared
  clearing.py note TEXT              keep a standing instruction of the user (state/notes.md); a plan for later
                                     work is a draft Story on the board instead
  clearing.py notes                  print them, to be read again after a clearing. They are the user's words: the file
                                     is for its owner alone (0600), and nothing else prints, logs or sends them
  clearing.py skip --by WHO          do not clear before the next Story; it holds for that one only
  clearing.py status                 that mark, and the last clearing

For whoever hands a Story over: read() shows the last clearing and the mark; ask() starts one and clear() goes on
with it, and both raise Waits when it is not safe now; use_skip() uses the mark up when the Story is handed over.

state/clearing.json has the last clearing: `asked`, `saved`, `clearing`, and at the end `cleared` or `failed` with the
role of the agent and why. For a session it holds what CAO gave as `last_active` just before the clear command went
out, `empty` once the session was seen to be, and `cleared` once the agent has named its role. A program that stopped
goes on from there: when `last_active` is still the same, the command was never typed; when it is not, the command is
not sent again.

Seen in a trial through CAO, once for each program, with one agent that was `completed`:
- `/clear` through `POST /terminals/<id>/input` emptied the session, and the terminal kept its id. The agent had
  forgotten a word that it was told before, and still gave the role of its profile. A message to its inbox was
  delivered and answered afterwards.
- The status was `idle` then, not `completed`: with Codex at every look, with Claude Code after `processing` for about
  18 seconds. A session that ends `completed` instead has answered the command as a text, so it was not emptied.
- The inbox still lists the messages from before as `delivered`: that says nothing about the session.
Not tried: a session that works, asks a person or has a message waiting (safe() keeps these out), and the conductor's
own model.

Only read in CAO's source (with tmux as its backend), so assumed:
- The input route pastes the text and presses Enter at once, past the inbox, also into a session that works. With
  `refuse_if_waiting` it answers 409 to one that waits for a person. It sets `last_active`, which nothing else sets but
  a delivered message and a key sent through CAO.
- A ready status can be old: it stays until the next turn is seen. `output_generation` counts whatever the session
  prints, and both programs draw something at least once a second while they work. So a session is ready when its
  status says so and it has printed nothing for QUIET seconds, which is longer than the 2 seconds between CAO's paste
  and its Enter.
- What a person types in the tmux window or in CAO's web terminal goes past CAO: `last_active` stays, and so do a
  `completed` status and its `status_generation`, even while the agent works on it. Only `output_generation` moves,
  but the end of the conductor's own answer moves it too, so its value at the answer proves nothing. What shows such
  typing is output within the QUIET seconds and, when the agent has replied, last words that are not the answer.
- Not to be seen before the command goes out: a text that was typed more than QUIET seconds ago and not sent (it goes
  out with the command, as a text), a message that was interrupted before the agent wrote anything, and what is typed
  in the moment between the last look and the command.
- An inbox message is `pending` until it is typed into a ready session; one that waits during a clearing comes into
  the cleared session. `failed` is never sent again by CAO.
- `GET /terminals/<id>/output?mode=last` is what the agent wrote last, with the output of a last command.
- The first input into a session after a start of CAO's server gets CAO's own memory in front, when that is on and has
  something for it. The command is then a text too.

Why each agent is asked for its role: CAO only knows the profile that a session was started with, and that says
nothing about what the agent still has. The id in the answer proves that it was given in this clearing.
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from alerts import read_team  # noqa: E402
from cao_api import CaoError  # noqa: E402
from story_store import now, open_stories  # noqa: E402
from team import ROLE_ORDER  # noqa: E402
from workplace import load  # noqa: E402

# What differs between the programs: the command that empties a session.
CLEAR = {'claude_code': '/clear', 'codex': '/clear'}
READY = ('idle', 'completed')
RUNS = ('asked', 'saved', 'clearing')
QUIET = 3       # seconds without output, before a session counts as ready
WAIT = 120      # seconds for a session to be empty, and for its answer
QUESTION = ('This is the kit, which has just cleared your session; it is no task. Which role do you have in the team? '
            'Answer here, without a tool and without a message, in one line: {} and then the name of your role, '
            'exactly as your profile gives it.')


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
def safe(cfg, cao):
    """'' when the seven sessions may be cleared now, else the first reason why not. Takes QUIET seconds."""
    if load(cfg['kit']).get('paused'):      # read from the file each time, as the receiver does
        return 'the kit is paused'
    stories = open_stories(cfg)
    if stories:
        return f"{','.join(stories)} is not closed"
    team, before = (read_team(cfg) or {}).get('roles') or {}, {}
    for role in ROLE_ORDER:
        if role not in team:
            return f'{role} is not in state/team.json'
        try:
            before[role] = cao.terminal(team[role]['id'])
        except CaoError as exc:
            if exc.status != 404:
                raise
            return f'{role} is gone'
        if before[role]['status'] not in READY:
            return f"{role} is {before[role]['status']}"
    for role in ROLE_ORDER:
        later = set()       # whose newer message was delivered: an older one of theirs that failed is made up for
        for message in cao.inbox(team[role]['id'], limit=100):
            if message['status'] == 'pending' or message['status'] == 'failed' and message['sender_id'] not in later:
                return f"{role} did not get message {message['id']} ({message['status']})"
            later.add(message['sender_id'])
    time.sleep(QUIET)
    for role in ROLE_ORDER:
        after = cao.terminal(team[role]['id'])
        if after['status'] not in READY or after['output_generation'] != before[role]['output_generation']:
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
        data['clearing'] = {'id': secrets.token_hex(4), 'story': story, 'state': 'asked', 'asked_at': now(),
                            'sessions': {}}
        return data['clearing']


def clear(cfg, cao):
    """Clears the seven sessions after the conductor's answer, or goes on with it, and returns the clearing: `cleared`,
    or `failed` with the `role` of the first agent that failed and `why`. Raises Waits when it is not safe to go on
    now, and the error of a CAO that cannot be reached: the next call goes on. It takes minutes."""
    row = read(cfg).get('clearing') or {}
    if row.get('state') not in ('saved', 'clearing'):
        raise Waits('the conductor has not answered')
    for role in ROLE_ORDER:             # the conductor first: a message is most likely to come to it
        if row['sessions'].get(role) == 'cleared':
            continue
        reason = safe(cfg, cao)         # each time: the sessions before this one took a while
        if reason:
            raise Waits(reason)
        team = read_team(cfg)['roles']
        # The answer has to be the last thing the conductor did: what came later, also from a person in its window,
        # was not saved.
        if row['state'] == 'saved' and f"SAVED {row['id']}" not in cao.last_message(team['conductor']['id']):
            with state(cfg) as data:
                del data['clearing']
            raise Waits('the conductor did something after its answer: it has to be asked again')
        why = clear_one(cfg, cao, row, role, team[role])
        if why:
            return change(cfg, state='failed', role=role, why=why)
        row = change(cfg, sessions={**row['sessions'], role: 'cleared'})
    return change(cfg, state='cleared')


def clear_one(cfg, cao, row, role, agent):
    """'' when this session was emptied and its agent named its role, else why not."""
    try:
        if row['sessions'].get(role) != 'empty':
            active = cao.terminal(agent['id'])['last_active']
            if row['sessions'].get(role) in (None, active):
                row.update(change(cfg, state='clearing', sessions={**row['sessions'], role: active}))
                cao.type_in(agent['id'], CLEAR[agent['provider']])
            if not ready(cao, agent['id'], lambda seen: seen['status'] == 'idle'):
                return f'not empty and ready within {WAIT} seconds'
            row.update(change(cfg, sessions={**row['sessions'], role: 'empty'}))
        cao.type_in(agent['id'], QUESTION.format(row['id']))
        answer = re.compile(rf"^\W*{row['id']}\s+{role}\W*$", re.MULTILINE | re.IGNORECASE)
        if not ready(cao, agent['id'], lambda seen: answer.search(cao.last_message(agent['id']))):
            return f'did not name its role within {WAIT} seconds'
    except CaoError as exc:
        if exc.status == 0:
            raise
        return str(exc)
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


def use_skip(cfg):
    """At the hand-over of a Story: the mark of `skip`, or None. It is gone then, and with it a clearing that runs."""
    with state(cfg) as data:
        if 'skip' in data:
            data.pop('clearing', None)
        return data.pop('skip', None)


# The commands ---------------------------------------------------------------------------
def answer_with(cfg, clearing_id, **values):
    with state(cfg) as data:
        row = data.get('clearing') or {}
        if (row.get('id'), row.get('state')) != (clearing_id, 'asked'):
            sys.exit(f'REFUSED no clearing {clearing_id} waits for an answer')
        row.update(values)


def show(cfg):
    data = read(cfg)
    row, skip = data.get('clearing'), data.get('skip')
    if skip:
        print(f"SKIP by={skip['by']} at={skip['at']}: the sessions are not cleared before the next Story")
    if row:
        done = sum(1 for value in row['sessions'].values() if value == 'cleared')
        print(f"CLEARING {row['id']} story={row['story']} state={row['state']} cleared={done}/{len(ROLE_ORDER)}"
              + (f" role={row['role']} why={row['why']}" if row['state'] == 'failed' else ''))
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
        answer_with(cfg, args.id, state='saved', stories=args.stories, notes=args.notes)
        print(f"SAVED {args.id} stories={','.join(args.stories) or 'none'} notes={'yes' if args.notes else 'no'}\n"
              f'Do nothing more and end your turn with this line: SAVED {args.id}')
    elif args.cmd == 'not-saved':
        answer_with(cfg, args.id, state='failed', role='conductor', why=args.why)
        print(f'NOT_SAVED {args.id}: nothing is cleared')
    elif args.cmd == 'note':
        with open(os.open(notes, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), 'a') as fh:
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


if __name__ == '__main__':
    main()
