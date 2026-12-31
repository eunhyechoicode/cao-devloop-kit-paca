"""Runs git for the Analyst's clone. It asks nobody for a password, works on no other repository, and nothing of it goes
on when the call is over."""
import os
import subprocess
import time
from contextlib import suppress

from shared.end_process_group import end_process_group

# No question in the terminal, in a window of git or of ssh, or in one of Git Credential Manager.
NO_QUESTIONS = {'GIT_TERMINAL_PROMPT': '0', 'GIT_ASKPASS': '', 'SSH_ASKPASS_REQUIRE': 'never',
                'GCM_INTERACTIVE': 'never'}
# They lead git to another repository than the one it is told. The list is that of `git rev-parse --local-env-vars`.
REPOSITORY_VARIABLES = {
    'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_CONFIG', 'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT',
    'GIT_OBJECT_DIRECTORY', 'GIT_DIR', 'GIT_WORK_TREE', 'GIT_IMPLICIT_WORK_TREE', 'GIT_GRAFT_FILE', 'GIT_INDEX_FILE',
    'GIT_NO_REPLACE_OBJECTS', 'GIT_REPLACE_REF_BASE', 'GIT_PREFIX', 'GIT_SHALLOW_FILE', 'GIT_COMMON_DIR'}
# Git starts these in a session of their own, where stopping its process group does not reach them.
NO_BACKGROUND_PROCESSES = ('-c', 'maintenance.auto=false', '-c', 'gc.auto=0', '-c', 'core.fsmonitor=false')


class GitFailed(Exception):
    """The message is for the Analyst: what git itself said, maybe with an address, goes to standard error only."""


def run_git(command, *args, clone=None, deadline=None):
    """What this command of git prints. With `clone` it works there and nowhere else, also when that one is broken. With
    `deadline`, a time of time.monotonic(), it is stopped then."""
    in_clone = [f'--git-dir={clone}/.git', f'--work-tree={clone}'] if clone else []
    environment = {name: value for name, value in os.environ.items() if name not in REPOSITORY_VARIABLES}
    with subprocess.Popen(['git', *NO_BACKGROUND_PROCESSES, *in_clone, command, *args], cwd=clone,
                          env=environment | NO_QUESTIONS, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          start_new_session=True) as git:       # so it has no terminal, and a process group of its own
        try:
            printed, _ = git.communicate(timeout=None if deadline is None else max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise GitFailed(f'git {command} took too long') from None
        finally:
            with suppress(ProcessLookupError, PermissionError):     # nothing is left; macOS says it the second way
                end_process_group(git.pid)
    if git.returncode:
        raise GitFailed(f'git {command} ended with exit status {git.returncode}')
    return os.fsdecode(printed).strip()     # a name may have a carriage return or be no UTF-8: it stays as it is
