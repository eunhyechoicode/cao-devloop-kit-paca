"""Ends the process group of a program that the kit started. No other code of the kit calls os.kill or os.killpg: with a
wrong number they end processes that the kit did not start, up to all of the user. Library only."""
import os
import signal


class WrongProcessGroup(Exception):
    """The number is not that of a group that the kit started. Nothing was ended."""


def end_process_group(process_group):
    """End every program of this group at once, with SIGKILL. `process_group` is its number: the process id of the
    program that was started in a group of its own. An error of the system goes to the caller, also when the group is
    gone."""
    # The type comes first: a MagicMock counts as 1. No message has the number, as to write it out can fail.
    if type(process_group) is not int:
        raise WrongProcessGroup('the number of the process group to end is no real whole number')
    if process_group <= 1:
        raise WrongProcessGroup('the number of the process group to end is 1 or less, which names no single group')
    if process_group == os.getpgrp():
        raise WrongProcessGroup("the process group to end is the kit's own")
    os.killpg(process_group, signal.SIGKILL)
