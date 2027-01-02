"""Runs `chunkhound index` in one clone, and ends it when its time is over. run_chunkhound.py has main() run in a
process of its own, between a command of the kit and ChunkHound. That process has a session of its own and inherits the
lock of the index, so ChunkHound keeps the time limit and the lock also when the command is killed. Library only.

It reads all that ChunkHound writes, so no full pipe holds ChunkHound up, and prints only why_run_was_not_complete().
When ChunkHound failed, it takes the mark away that ChunkHound has an embedding provider."""
import os
import signal
import subprocess
import sys
import time
from contextlib import suppress
from selectors import EVENT_READ, DefaultSelector

from shared.chunkhound.index_state import remove_provider_mark
from shared.chunkhound.run_chunkhound import COMPLETE, why_run_was_not_complete
from shared.end_process_group import end_process_group

MOST_BYTES_AT_ONCE = 65536


def run_chunkhound_with_time_limit(seconds, lock, clone, *options):
    """None when the index is complete, else the reason. `lock` is the number of the open file. ChunkHound inherits it
    too: it keeps the lock when this process is ended before it."""
    end = time.monotonic() + seconds
    ended_children = pipe_of_ended_children()
    try:
        chunkhound = subprocess.Popen(['chunkhound', 'index', '.', *options], cwd=clone, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                                      pass_fds=[lock])
    except OSError:
        return 'ChunkHound could not be started'
    with chunkhound:
        try:
            pipes, written, end_now = DefaultSelector(), (bytearray(), bytearray()), bytearray()
            for pipe, read in ((chunkhound.stdout, written[0]), (chunkhound.stderr, written[1]), (sys.stdin, end_now),
                               (ended_children, bytearray())):
                pipes.register(pipe, EVENT_READ, read)
            while not (ended := has_ended(chunkhound)) and not end_now and (left := end - time.monotonic()) > 0:
                read_what_is_there(pipes, left)
        finally:        # before it is waited for, at the end of this `with`: until then its number is no other group's
            with suppress(ProcessLookupError, PermissionError):     # nothing is left; macOS says it the second way
                end_process_group(chunkhound.pid)
        if not ended:
            return f'ChunkHound did not end within {seconds} s'
        while time.monotonic() < end and read_what_is_there(pipes, 0):
            pass
    if chunkhound.returncode:       # a run that was ended for its time, or not started, says nothing of the provider
        remove_provider_mark(clone)
    return why_run_was_not_complete(chunkhound.returncode, b'\n'.join(written))


def pipe_of_ended_children():
    """There is something to read in it as soon as a child of this process has ended."""
    reads, writes = os.pipe()
    os.set_blocking(writes, False)
    signal.set_wakeup_fd(writes)
    signal.signal(signal.SIGCHLD, lambda *_: None)      # without a handler nothing is written
    return reads


def has_ended(process):
    """Asked without waiting for it, which would give its number free."""
    return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def read_what_is_there(pipes, seconds):
    """Waits at most so long until one of them has something. False when none had."""
    ready = pipes.select(seconds)
    for pipe, _ in ready:
        part = os.read(pipe.fd, MOST_BYTES_AT_ONCE)
        pipe.data.extend(part)
        if not part:        # no program is left that could write into it
            pipes.unregister(pipe.fileobj)
    return bool(ready)


def main():
    seconds, lock, *clone_and_options = sys.argv[1:]
    print(run_chunkhound_with_time_limit(int(seconds), int(lock), *clone_and_options) or COMPLETE, end='')
