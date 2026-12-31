"""The answer of the merge gate, for the gate itself and for devloop-pr-watch, which starts it. Library only."""
from enum import StrEnum


class Decision(StrEnum):
    """The gate's answer, the first word of its line. More on each is at the head of commands/merge_gate.py."""
    ARM = 'ARM'                         # auto-merge may be turned on
    DENY = 'DENY'                       # out of scope, or the kit is paused
    WAIT = 'WAIT'                       # in scope, but not yet, for example while a check runs
    HOLD = 'HOLD'                       # something must be fixed or read first
    ESCALATE_SIZE = 'ESCALATE_SIZE'     # too big, and nobody is named who could approve it
    STALLED = 'STALLED'                 # it is armed and GitHub could merge it, but has not
    WAIT_HUMAN_APPROVAL = 'WAIT_HUMAN_APPROVAL'


EXIT_CODES = {Decision.ARM: 0, Decision.DENY: 1, Decision.WAIT: 3, Decision.HOLD: 5, Decision.ESCALATE_SIZE: 6,
              Decision.STALLED: 7, Decision.WAIT_HUMAN_APPROVAL: 8}

# Why the gate did nothing, after HOLD record_in_use: it asked GitHub, and there is nothing to turn off.
AUTO_MERGE_IS_NOT_ON = 'auto-merge is not on'
