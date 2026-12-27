"""How far the clearing of the team's sessions is, for the command that clears them and for the receiver, which hands a
Story over after it. Library only."""
from enum import StrEnum


class ClearingState(StrEnum):
    """The state of a clearing. Each session in it has a step of its own: SessionStep in commands/clearing.py."""
    ASKED = 'asked'                 # the conductor is to save what only its session knows
    SAVED = 'saved'                 # the conductor answered that it did
    CLEARING = 'clearing'
    CLEARED = 'cleared'             # all seven sessions are
    FAILED = 'failed'               # also when the conductor could not save something
    SKIPPED = 'skipped'             # the user's mark let the Story go without one


RUNS = (ClearingState.ASKED, ClearingState.SAVED, ClearingState.CLEARING)
