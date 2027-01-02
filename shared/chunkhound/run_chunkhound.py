"""Runs `chunkhound index` in one clone, and ends it when its time is over. What ChunkHound does is taken from the
source of 7.0.0. Library only."""
import re
import subprocess
from contextlib import suppress

from shared.connections import CHUNKHOUND_INDEX_TIMEOUT_SECONDS
from shared.end_process_group import end_process_group


def why_index_is_not_complete(clone, force_reindex, lock):
    """Makes the index or brings it up to date. None when it is complete, else the reason, which has nothing that
    ChunkHound wrote: a key may be in it. ChunkHound inherits the open file `lock`."""
    command = ['chunkhound', 'index', '.', *(['--force-reindex'] if force_reindex else [])]
    try:
        chunkhound = subprocess.Popen(command, cwd=clone, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, start_new_session=True, pass_fds=[lock.fileno()])
    except OSError:
        return 'ChunkHound could not be started'
    with chunkhound:
        try:
            written = chunkhound.communicate(timeout=CHUNKHOUND_INDEX_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            return f'ChunkHound did not end within {CHUNKHOUND_INDEX_TIMEOUT_SECONDS} s'
        finally:
            with suppress(ProcessLookupError, PermissionError):     # nothing is left; macOS says it the second way
                end_process_group(chunkhound.pid)
    if chunkhound.returncode:
        return f'ChunkHound ended with exit status {chunkhound.returncode}'
    reasons = []        # one run can have both
    if not reports_no_errors(b'\n'.join(written)):
        reasons.append('ChunkHound did not report `Errors: 0 files`')
    if skipped := count_files_skipped_for_time_limit(b'\n'.join(written)):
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
