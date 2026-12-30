"""Brings the Analyst's clone to the newest commit of the origin's default branch, and prints one line about it, which
Claude Code gives to the Analyst."""
import fcntl
import re
import time
from contextlib import contextmanager, suppress
from functools import partial

from commands.analyst_folder.clone_mark import clone_in, open_mark
from commands.analyst_folder.run_git import GitFailed, run_git
from shared.connections import ANALYST_COMMIT_SECONDS, ANALYST_UPDATE_TIMEOUT_SECONDS, LOCK_RETRY_SECONDS

# Its lock is held while HEAD moves, and from the reading of HEAD for the line about a failure until that is printed. An
# update that waited in vain for the lock on the mark reads HEAD while another one works.
HEAD_LOCK = '.git/devloop-head-lock'


def update_clone(folder):
    deadline = time.monotonic() + ANALYST_UPDATE_TIMEOUT_SECONDS
    clone = clone_in(folder)
    mark = open_mark(clone)
    if not mark:
        print(f'The code was not updated and may be old: `devloop analyst_clone make` did not make {folder}, so '
              'nothing was changed there.')
        return
    with mark:      # the line is printed before the lock is given back: until then the clone stays at its commit
        try:
            wait_for_lock(mark, deadline - ANALYST_COMMIT_SECONDS)
            branch, commit = bring_to_newest_commit(clone, deadline - ANALYST_COMMIT_SECONDS)
        except (GitFailed, OSError) as exc:
            print_failure(clone, exc, deadline)
        else:
            print(f'The code in clone/ is at commit {commit}, the newest one of the branch {branch}.', flush=True)


def wait_for_lock(file, deadline):
    while True:
        try:
            return fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if time.monotonic() + LOCK_RETRY_SECONDS > deadline:
                raise TimeoutError('another update did not end in time') from None
            time.sleep(LOCK_RETRY_SECONDS)


@contextmanager
def head_locked(clone, deadline):
    with open(clone / HEAD_LOCK, 'w') as file:
        wait_for_lock(file, deadline)
        yield


def bring_to_newest_commit(clone, deadline):
    """(the default branch of the origin, its newest commit). The caller has the lock."""
    git = partial(run_git, clone=clone, deadline=deadline)
    remove_what_a_stopped_git_left(clone / '.git')
    throw_local_changes_away(git)       # before the origin is asked: they are gone also when it does not answer
    default = re.search(r'^ref: refs/heads/([^\t]+)\tHEAD$', git('ls-remote', '--symref', 'origin', 'HEAD'), re.M)
    if not default:
        raise GitFailed('the origin names no default branch')
    # The full name, as a tag may have the short one. Without a refmap no other name in the clone can be in its way.
    git('fetch', '--quiet', '--refmap=', 'origin', f'refs/heads/{default[1]}')
    try:
        git('read-tree', '--reset', '-u', 'FETCH_HEAD')     # the files; HEAD moves in a step of its own, a short one
        with head_locked(clone, deadline):
            git('update-ref', '--no-deref', 'HEAD', 'FETCH_HEAD')
    except (GitFailed, OSError) as exc:
        raise GitFailed(f'{exc}, and some files may be from the newer commit already') from None
    return default[1], git('rev-parse', 'HEAD')


def remove_what_a_stopped_git_left(git_folder):
    """Its lock files, which would stop every later git, and the parts of a fetch. The caller has the lock on the clone,
    so no git works there."""
    for file in [*git_folder.rglob('*.lock'), *git_folder.glob('objects/*/tmp_*')]:
        file.unlink()


def throw_local_changes_away(git):
    git('reset', '--quiet', '--hard')
    # git clean passes over the folder of a submodule while the index has it. The second reset makes it again, empty.
    entries = git('ls-files', '--stage', '-z').split('\0')
    submodules = [entry.partition('\t')[2] for entry in entries if entry.startswith('160000 ')]
    git('update-index', '--force-remove', '--', *submodules)
    git('clean', '--quiet', '-ffdx')
    git('reset', '--quiet', '--hard')


def print_failure(clone, reason, deadline):
    with suppress(GitFailed, OSError), head_locked(clone, deadline):
        commit = run_git('rev-parse', 'HEAD', clone=clone, deadline=deadline)
        print(f'The code in clone/ may be old: it is from commit {commit}. The update failed: {reason}.', flush=True)
        return
    print(f'The code in clone/ may be old: its commit could not be read. The update failed: {reason}.', flush=True)
