"""Makes ChunkHound's index in each clone whose role has ChunkHound, or brings it up to date. A fault in one stops
nothing: it is one line, and the next clone comes. Library only.

An index has gaps when a run on it did not end well. ChunkHound takes a file whose embedding failed for indexed, so a
later run neither fills the gap nor tells of it, and only --force-reindex does. The kit never does that by itself, as it
costs money: it keeps a mark and says so."""
import os
import shutil

from shared.chunkhound.ignore_in_clone import NO_CLONE, why_git_does_not_ignore
from shared.chunkhound.index_state import (IndexInUse, index_locked, is_marked_with_gaps, mark_with_gaps,
                                           mark_with_provider, path_of_gaps_mark, printable)
from shared.chunkhound.run_chunkhound import why_index_is_not_complete
from shared.team.roles import TeamRole
from shared.team.tools_of_roles import tools_for

HAS_GAPS = 'the index has gaps until `bin/devloop agent_tools index --force-reindex` ends without a fault'


def roles_with_chunkhound(cfg):
    return dict(tools_for(cfg, TeamRole)).get('chunkhound', [])


def clones_with_chunkhound(cfg):
    """(role, the real folder of its clone), with '' where the path of a role is empty. Roles that share a clone give it
    once, also when they name it in two ways."""
    found = set()
    for role in roles_with_chunkhound(cfg):
        clone = cfg['clones'][role] and os.path.realpath(cfg['clones'][role])
        if not clone or clone not in found:
            found.add(clone)
            yield role, clone


def index_clones(cfg, force_reindex=False):
    """Prints one line for each clone."""
    for role, clone in clones_with_chunkhound(cfg):
        if not clone:
            print(f'NOT_INDEXED {role}: clones.{role} is empty', flush=True)
            continue
        print(printable(index_clone(cfg, clone, force_reindex)), flush=True)


def index_clone(cfg, clone, force_reindex):
    """What came of it, as one line."""
    mark = None
    try:
        mark = path_of_gaps_mark(clone)
        if mark is None:
            return result_line('NOT_INDEXED', clone, NO_CLONE, has_gaps=False)
        with index_locked(cfg, clone) as lock:
            had_gaps = is_marked_with_gaps(mark)
            if reason := why_git_does_not_ignore(clone) or why_chunkhound_is_missing():
                return result_line('NOT_INDEXED', clone, reason, had_gaps)
            mark_with_gaps(mark)        # before the start: this command may be ended in the middle
            reason = why_index_is_not_complete(clone, force_reindex, lock)
            if not reason and had_gaps and not force_reindex:
                reason = 'an earlier run did not end well'
            if reason:
                return result_line('INDEX_HAS_GAPS', clone, reason, has_gaps=True)
            mark.unlink()
            mark_with_provider(clone)       # without one ChunkHound ends with an error, as no run has --no-embeddings
            return f'INDEXED {clone}'
    except IndexInUse:
        return f'NOT_INDEXED {clone}: another command of the kit makes this index now'
    except OSError as exc:      # of the kit's own files or of git: ChunkHound's are caught where it is started
        return result_line('NOT_INDEXED', clone, exc, has_gaps=mark is not None and is_marked_with_gaps(mark))


def why_chunkhound_is_missing():
    """Asked before the mark is set: an index that no run has touched has no new gaps."""
    return None if shutil.which('chunkhound') else 'chunkhound is not installed here, or not on PATH'


def result_line(word, clone, reason, has_gaps):
    return f'{word} {clone}: {reason}' + (f'; {HAS_GAPS}' if has_gaps else '')
