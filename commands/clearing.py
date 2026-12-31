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

For whoever hands a Story over: shared/team/clear_sessions.py has the functions for that, and clearing_state.py beside
it the file. What is called safe() below is why_clearing_must_wait() there, and QUIET is QUIET_SECONDS.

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

Seen twice before a Story on a real Paca, through a real CAO: all seven sessions were cleared, 7 of 7, and a person
looked at each window. That was the kit before its code was put in order (up to 274e7ce); the present code was tested with
stand-ins only and has not run yet as an installed kit with a real Paca and a real CAO.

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
import os
import sys

from shared.team.clear_sessions import AnswerRefused, set_skip_mark, take_conductor_answer
from shared.team.clearing_state import ClearingState, read_clearing_file
from shared.team.roles import TeamRole
from shared.story.records import now
from shared.settings import load


def take_answer_or_exit(cfg, clearing_id, **values):
    try:
        take_conductor_answer(cfg, clearing_id, **values)
    except AnswerRefused as exc:
        sys.exit(f'REFUSED {exc}')


def do_saved(cfg, clearing_id, stories, notes):
    take_answer_or_exit(cfg, clearing_id, state=ClearingState.SAVED, stories=stories, notes=notes)
    print(f"SAVED {clearing_id} stories={','.join(stories) or 'none'} notes={'yes' if notes else 'no'}\n"
          f'Do nothing more and end your turn with this line: SAVED {clearing_id}')


def do_not_saved(cfg, clearing_id, why):
    take_answer_or_exit(cfg, clearing_id, state=ClearingState.FAILED, role=TeamRole.CONDUCTOR, why=why)
    print(f'NOT_SAVED {clearing_id}: nothing is cleared')


def notes_path(cfg):
    return os.path.join(cfg['state_dir'], 'notes.md')


def do_note(cfg, text):
    with open(os.open(notes_path(cfg), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), 'a') as fh:
        os.fchmod(fh.fileno(), 0o600)       # the file may have been put back with another mode
        fh.write(f"- {now()} {' '.join(text.split())}\n")
    print('NOTED')


def do_notes(cfg):
    if not os.path.exists(notes_path(cfg)):
        sys.exit('NO_NOTES')
    with open(notes_path(cfg)) as fh:
        print(fh.read().strip())


def do_skip(cfg, by):
    set_skip_mark(cfg, by)
    do_status(cfg)


def do_status(cfg):
    clearing_file = read_clearing_file(cfg)
    clearing, skip_mark = clearing_file.get('clearing'), clearing_file.get('skip')
    if skip_mark:
        print(f"SKIP by={skip_mark['by']} at={skip_mark['at']}: the sessions are not cleared before the next Story")
    if clearing:
        failed = clearing['state'] == ClearingState.FAILED
        print(f"CLEARING {clearing['id']} story={clearing['story']} state={clearing['state']} "
              f"cleared={clearing['cleared']}" + (f" role={clearing['role']} why={clearing['why']}" if failed else ''))
    if not clearing_file:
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
    if args.cmd == 'saved':
        return do_saved(cfg, args.id, args.stories, args.notes)
    if args.cmd == 'not-saved':
        return do_not_saved(cfg, args.id, args.why)
    if args.cmd == 'note':
        return do_note(cfg, args.text)
    if args.cmd == 'notes':
        return do_notes(cfg)
    if args.cmd == 'skip':
        return do_skip(cfg, args.by)
    if args.cmd == 'status':
        return do_status(cfg)
