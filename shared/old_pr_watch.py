"""Whether a devloop-pr-watch from before it had this name still runs. Read only. Library only."""
import fcntl
import os


def old_pr_watch(cfg):
    """'' when none runs, else a line that names it and says how to stop it. Each one holds this lock, however it was
    started, with its process id in it. The new one has a lock of its own, which alone would let both run."""
    try:
        with open(os.path.join(cfg['state_dir'], 'watch', 'watch.lock')) as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                process = lock.read()
                return ('OLD_PROGRAM devloop-watch, the pr-watch from before the update, still runs as process '
                        f"{process}. Stop it with `tmux kill-session -t '=devloop-watch'`, as a unit with "
                        f'`systemctl --user disable --now devloop-watch`, else with `kill {process}`')
    except FileNotFoundError:
        pass
    return ''
