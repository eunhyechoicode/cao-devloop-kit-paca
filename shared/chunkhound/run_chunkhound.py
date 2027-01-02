"""Has `chunkhound index` run in one clone, and says whether the index is complete. run_with_time_limit.py runs it, in
a process of its own. What ChunkHound does is taken from the source of 7.0.0. Library only."""
import re
import subprocess
import sys
from contextlib import suppress

from shared.connections import CHUNKHOUND_INDEX_TIMEOUT_SECONDS
from shared.kit_folder import KIT_FOLDER

COMPLETE = 'complete'       # the answer of run_with_time_limit.py when nothing is missing; any other one is the reason
NO_ANSWER = "the kit's process that keeps ChunkHound's time limit failed"


def why_index_is_not_complete(clone, force_reindex, lock):
    """Makes the index or brings it up to date. None when it is complete, else the reason, which has nothing that
    ChunkHound wrote: a key may be in it. What makes the index inherits the open file `lock`, and goes on when this
    command is killed. Any other end of this command, such as Ctrl-C, ends it too."""
    # -E: that process finds `shared` in its working folder also when PYTHONSAFEPATH is set. ChunkHound inherits the
    # variable as it is.
    command = [sys.executable, '-E', '-c', 'from shared.chunkhound.run_with_time_limit import main; main()',
               str(CHUNKHOUND_INDEX_TIMEOUT_SECONDS), str(lock.fileno()), clone,
               *(['--force-reindex'] if force_reindex else [])]
    try:
        program = subprocess.Popen(command, bufsize=0, cwd=KIT_FOLDER, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=[lock.fileno()])
    except OSError:
        return NO_ANSWER
    with program:
        try:
            answer = program.stdout.read().decode()
        finally:
            with suppress(BrokenPipeError):     # it has ended already
                program.stdin.write(b'end now')
    if program.returncode or not answer:
        return NO_ANSWER
    return None if answer == COMPLETE else answer


def why_run_was_not_complete(exit_status, written):
    """None when it was, by how ChunkHound ended and what it wrote."""
    if exit_status:
        return f'ChunkHound ended with exit status {exit_status}'
    reasons = []        # one run can have both
    if not reports_no_errors(written):
        reasons.append('ChunkHound did not report `Errors: 0 files`')
    if skipped := count_files_skipped_for_time_limit(written):
        reasons.append(f'files that ChunkHound skipped for its own time limit: {skipped}. Before a forced run, set a '
                       'higher CHUNKHOUND_INDEXING__PER_FILE_TIMEOUT_SECONDS in the environment, or name the file '
                       "under indexing.exclude in ChunkHound's settings")
    return '; '.join(reasons) or None


def reports_no_errors(written):
    """Whether its summary is there and says so. ChunkHound ends with exit status 0 also when files had errors, and
    when it was interrupted."""
    return {line.strip() for line in written.splitlines() if b'Errors:' in line} == {b'Errors: 0 files'}


def count_files_skipped_for_time_limit(written):
    """By the line that its summary has only when there are some. They are not among its errors."""
    found = re.search(rb'^[ \t]*Timeout: (\d+) files\s*$', written, re.MULTILINE)
    return int(found[1]) if found else 0
