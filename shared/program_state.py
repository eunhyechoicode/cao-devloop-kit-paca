"""Whether devloop-pr-watch and devloop-paca-receiver run: what each of them writes about itself, and what the other
one, `devloop check` and start.sh read from it. Library only.

It is told by three files in the program's folder in state/:

  watch.lock or receiver.lock   the program holds a lock on it as long as it runs, in tmux, as a systemd unit or started
                                by hand. The lock ends with its process
  heartbeat                     the time at which the program wrote it last. The first one comes once it has its lock
  stopped_by_person             there since a person stopped the program with start.sh stop, until it has its lock again
"""
import fcntl
import math
import os
import sys
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum

from shared.clock import time_text, utcnow
from shared.connections import GATE_SECONDS, SESSION_TIMEOUT_SECONDS
from shared.settings import SETTINGS, board_on, dotted
from shared.settings_check import check_receiver, fits
from shared.write_file import write_in_one_step

HEARTBEAT, STOPPED_BY_PERSON = 'heartbeat', 'stopped_by_person'


@dataclass(frozen=True)
class Program:
    name: str               # its folder in state/ has it too
    lock_file: str
    interval: str           # the setting with the time between two of its rounds
    longest_step: int       # in seconds: the longest time limit of one step between two heartbeats
    start_script: str


PR_WATCH = Program('devloop-pr-watch', 'watch.lock', 'watch.interval_seconds', GATE_SECONDS,
                   'services/pr_watch/start.sh')
# It waits so long for a session that it clears. It writes heartbeats during that wait too, because the requests to CAO
# come on top of it: so a clearing never has two that are further apart than this.
PACA_RECEIVER = Program('devloop-paca-receiver', 'receiver.lock', 'paca_receiver.read_interval_seconds',
                        SESSION_TIMEOUT_SECONDS, 'services/paca_receiver/start.sh')


class ProgramState(StrEnum):
    RUNS = 'runs'
    HANGS = 'hangs'                             # it holds its lock, and its heartbeat is too old
    STOPPED_BY_PERSON = 'stopped_by_person'
    DEAD = 'dead'
    NEVER_STARTED = 'never_started'


# What the program does -----------------------------------------------------------------
def begin_to_run(store, program):
    """Takes the program's lock, and ends this process when another one has it. Then the program runs: the note of a
    stop goes, and the first heartbeat comes. Returns the open file, which the program keeps: the lock ends with it."""
    lock = take_lock_or_exit(store, program, program.lock_file)
    with suppress(FileNotFoundError):
        os.unlink(store.path(STOPPED_BY_PERSON))
    write_heartbeat(store)
    return lock


def take_lock_or_exit(store, program, lock_file):
    """The open file with its lock, and the process id in it for a person who looks there."""
    path = store.path(lock_file)
    lock = open(path, 'a')      # not 'w', which empties the file of the one that runs
    while not has_taken_lock(lock):
        if is_locked(path):     # else only a look was in the way, which is over in a moment
            lock.close()
            sys.exit(f'another {program.name} is already running (state/{program.name}/{program.lock_file})')
    lock.truncate(0)
    print(os.getpid(), file=lock, flush=True)
    return lock


def has_taken_lock(lock):
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def write_heartbeat(store):
    """One that cannot be written is a line in the log, and ends nothing."""
    try:
        write_in_one_step(store.path(HEARTBEAT), time_text(utcnow()) + '\n')
    except OSError as exc:
        with suppress(OSError):     # on a full disk the log cannot be written either
            store.log(f'the heartbeat was not written: {exc.strerror}')


# What others read ----------------------------------------------------------------------
def is_locked(path):
    """Whether a program holds this lock. The look has a shared lock for a moment, which another look does not mind and
    for which take_lock_or_exit() tries again."""
    try:
        with open(path) as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False


def read_heartbeat(path):
    """Its time, or None when the file is missing or has none."""
    try:
        with open(path, encoding='utf-8') as fh:
            heartbeat_at = datetime.fromisoformat(fh.read().strip())
    except (OSError, ValueError):
        return None
    return heartbeat_at if heartbeat_at.tzinfo else None


def is_too_old(cfg, program, heartbeat_at):
    """So is one that is missing or newer than now."""
    if not heartbeat_at:
        return True
    return not 0 <= (utcnow() - heartbeat_at).total_seconds() <= seconds_until_too_old(cfg, program)


def seconds_until_too_old(cfg, program):
    interval = dotted(cfg, program.interval)
    table, name = program.interval.split('.')
    if not fits(SETTINGS[table][name], interval):   # the program goes on with its last good one, unknown here
        return math.inf
    return max(2 * interval, interval + program.longest_step)


def find_program_state(cfg, program):
    """(its ProgramState, the time of its last heartbeat or None when that is not known). For STOPPED_BY_PERSON it is
    the time of the stop."""
    lock, heartbeat, note = (os.path.join(cfg['state_dir'], program.name, file)
                             for file in (program.lock_file, HEARTBEAT, STOPPED_BY_PERSON))
    holds_its_lock, heartbeat_at = is_locked(lock), read_heartbeat(heartbeat)
    if holds_its_lock:
        return ProgramState.HANGS if is_too_old(cfg, program, heartbeat_at) else ProgramState.RUNS, heartbeat_at
    with suppress(FileNotFoundError):
        return ProgramState.STOPPED_BY_PERSON, datetime.fromtimestamp(os.stat(note).st_mtime, timezone.utc)
    if os.path.exists(lock) or os.path.exists(heartbeat):
        return ProgramState.DEAD, heartbeat_at
    return ProgramState.NEVER_STARTED, None


def program_lines(cfg):
    """(ProgramState, a line that says it in words) for each program. Nothing is said of the receiver while the settings
    have no board or its own are not filled in."""
    has_receiver = board_on(cfg) and not check_receiver(cfg)[1]
    for program in (PR_WATCH, PACA_RECEIVER) if has_receiver else (PR_WATCH,):
        program_state, time = find_program_state(cfg, program)
        yield program_state, f'PROGRAM {program.name} {in_words(program, program_state, time)}'


def in_words(program, program_state, time):
    at, starts_it = time_text(time) if time else 'an unknown time', f'{program.start_script} starts it'
    if program_state == ProgramState.RUNS:
        return f'runs: its last heartbeat is {(utcnow() - time).total_seconds():.0f} seconds old'
    if program_state == ProgramState.HANGS:
        return f'hangs: it holds its lock, but its last heartbeat is from {at}'
    if program_state == ProgramState.STOPPED_BY_PERSON:
        return f'does not run: a person stopped it at {at}. {starts_it}'
    if program_state == ProgramState.DEAD:
        return f'is dead: start.sh did not stop it, and its last heartbeat is from {at}. {starts_it}'
    return f'was never started. {starts_it}'
