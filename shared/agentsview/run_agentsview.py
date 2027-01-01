"""Runs one command of AgentsView, and ends it when its time is over. Library only."""
import subprocess
import time
from contextlib import suppress

from shared.end_process_group import end_process_group


def run_agentsview(arguments, environment, deadline):
    """What it printed, or None when it ended with another status than 0. At `deadline`, a time of time.monotonic(), it
    is ended, and after it none is started: both are a TimeoutError. Another OSError says that it could not be started.
    A server that it started goes on: AgentsView starts that one in a session, and so in a process group, of its own."""
    if time.monotonic() >= deadline:
        raise TimeoutError
    with subprocess.Popen(['agentsview', *arguments], env=environment, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True) as agentsview:
        try:
            printed, _ = agentsview.communicate(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise TimeoutError from None
        finally:
            with suppress(ProcessLookupError, PermissionError):     # nothing is left; macOS says it the second way
                end_process_group(agentsview.pid)
    return None if agentsview.returncode else printed
