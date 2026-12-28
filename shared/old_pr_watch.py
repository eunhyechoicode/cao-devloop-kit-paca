"""Whether a devloop-pr-watch from before it had this name still runs. It writes nothing, and holds a shared lock
for a moment. Library only."""
import fcntl
import os
import shlex


def old_pr_watch(cfg):
    """'' when none runs, else a line that names it and says how to stop it. Each one holds this lock, however it was
    started, with its process id in it. The new one has a lock of its own, which alone would let both run."""
    path = os.path.join(cfg['state_dir'], 'watch', 'watch.lock')
    try:
        with open(path) as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                process = lock.read() or '<N>'      # a second start of the old one empties the file
                return ('OLD_PROGRAM devloop-watch, the pr-watch from before the update, still runs as process '
                        f"{process}, which `lsof {shlex.quote(path)}` shows. Stop it with `kill {process}`, or when it "
                        "is this kit's unit with `systemctl --user disable --now devloop-watch`")
    except FileNotFoundError:
        pass
    return ''
