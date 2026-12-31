"""Runs semble on the Analyst's clone, with the models that are on this machine already, or loads them when it is told
to. Nothing of the caller's environment leads it elsewhere, and nothing of it goes on when the call is over. The
arguments, the form of the results and the words about a missing model are those of semble 0.9.2."""
import json
import os
import pwd
import subprocess
import tempfile
import time
from contextlib import suppress

from shared.end_process_group import end_process_group

NOTHING_FOUND = {'error': 'No results found.'}      # with exit status 0
MODEL_IS_MISSING = b'Could not download'            # in its standard error, for each of its two models


class SembleFailed(Exception):
    """The message is for the Analyst and has nothing that semble printed."""


def run_semble(query, clone, most_results, deadline=None, offline=True):
    """The results for this query, each as (path in the clone, first line, last line). At `deadline`, a time of
    time.monotonic(), semble is stopped, and after it none is started: both are a TimeoutError. Only without `offline`
    may it load a model that is not on this machine."""
    # After `--` nothing is read as an option.
    command = ['semble', 'search', '--content', 'code', '--top-k', str(most_results), '--max-snippet-lines', '0',
               '--format', 'json', '--', query, str(clone)]
    environment = {'PATH': os.environ['PATH'], 'HOME': pwd.getpwuid(os.getuid()).pw_dir,
                   **({'HF_HUB_OFFLINE': '1'} if offline else {})}
    # It takes a folder with the name of its model from the working folder, and the ignore files between that and the
    # clone: an empty folder has neither.
    with tempfile.TemporaryDirectory() as empty_folder:
        # Last, as the lookup of the account may have asked the network.
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError
        try:
            semble = subprocess.Popen(command, cwd=empty_folder, env=environment, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        except OSError:
            raise SembleFailed('semble could not be started on this machine') from None
        with semble:
            try:
                printed, errors = semble.communicate(
                    timeout=None if deadline is None else max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                raise TimeoutError from None
            finally:
                with suppress(ProcessLookupError, PermissionError):     # nothing is left; macOS says it the second way
                    end_process_group(semble.pid)
    if semble.returncode and MODEL_IS_MISSING in errors:
        raise SembleFailed('the model of semble is not on this machine')
    if semble.returncode:
        raise SembleFailed('semble failed')
    return results_in(printed)


def results_in(printed):
    with suppress(ValueError, LookupError, TypeError, RecursionError):      # so it is no JSON, or has another form
        answer = json.loads(printed)
        if answer == NOTHING_FOUND:
            return []
        results = [(result['file_path'], result['start_line'], result['end_line']) for result in answer['results']]
        if isinstance(answer['results'], list) and all(
                [type(value) for value in result] == [str, int, int] for result in results):
            return results
    raise SembleFailed('semble did not print a result')
