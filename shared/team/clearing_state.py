"""How far the clearing of the team's sessions is: the state of a clearing, the step of each session in it, and the file
state/clearing.json, which has both. The head of commands/clearing.py says what stands in the file; clear_sessions.py
does the clearing. Library only."""
import fcntl
import json
import os
from contextlib import contextmanager
from enum import StrEnum

from shared.write_file import write_in_one_step


class ClearingState(StrEnum):
    """The state of a clearing. Each session in it has a step of its own: SessionStep."""
    ASKED = 'asked'                 # the conductor is to save what only its session knows
    SAVED = 'saved'                 # the conductor answered that it did
    CLEARING = 'clearing'
    CLEARED = 'cleared'             # all seven sessions are
    FAILED = 'failed'               # also when the conductor could not save something
    SKIPPED = 'skipped'             # the user's mark let the Story go without one


RUNNING_STATES = (ClearingState.ASKED, ClearingState.SAVED, ClearingState.CLEARING)


class SessionStep(StrEnum):
    """How far the clearing of one session is."""
    SENDING = 'sending'             # the command that empties it goes out
    EMPTY = 'empty'                 # the sign was seen
    CLEARED = 'cleared'             # and its agent has named its role


def read_clearing_file(cfg):
    """{'clearing': the last one, 'skip': the mark}, each only when there is one."""
    try:
        with open(os.path.join(cfg['state_dir'], 'clearing.json')) as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


@contextmanager
def change_clearing_file(cfg):
    """The same under a lock, to be changed: it is written when the block ends without an error."""
    path = os.path.join(cfg['state_dir'], 'clearing.json')
    with open(os.path.join(cfg['state_dir'], '.clearing.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        clearing_file = read_clearing_file(cfg)
        yield clearing_file
        write_in_one_step(path, json.dumps(clearing_file, indent=2, ensure_ascii=False))


def change_running_clearing(cfg, **values):
    """Change the clearing that runs, and return it."""
    with change_clearing_file(cfg) as clearing_file:
        clearing_file['clearing'].update(values)
        return clearing_file['clearing']
