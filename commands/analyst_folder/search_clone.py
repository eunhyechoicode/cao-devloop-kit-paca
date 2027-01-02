"""Searches the code in the Analyst's clone with semble, and makes the answer for the Analyst: a short list of places.
The texts in it are read from the clone here. Of semble only the paths and the lines are used, once they are checked."""
import os
import re
import time

from commands.analyst_folder.clone_mark import clone_in, open_mark
from commands.analyst_folder.project_settings import KEY_FILE_NAMES
from commands.analyst_folder.run_semble import SembleFailed, run_semble
from commands.analyst_folder.update_clone import wait_for_lock
from shared.connections import ANALYST_SEARCH_TIMEOUT_SECONDS

LONGEST_QUERY = 500     # characters
MOST_PLACES = 5
MOST_LINES = 10         # of one place


class NoSearch(Exception):
    """The message is the answer for the Analyst."""


def search_clone(folder, query):
    """The answer for this query, which may be any text."""
    deadline = time.monotonic() + ANALYST_SEARCH_TIMEOUT_SECONDS
    if not query.strip() or len(query) > LONGEST_QUERY:
        raise NoSearch(f'Nothing was searched: the text has to have 1 to {LONGEST_QUERY} characters, and not only '
                       'spaces.')
    if not can_be_given_to_a_program(query):
        raise NoSearch('Nothing was searched: the text has a character that cannot be given to a program.')
    clone = clone_in(folder)
    mark = open_mark(clone)
    if not mark:
        raise NoSearch('Nothing was searched: the search is not set up, as `devloop analyst_clone make` did not make '
                       'its folder.')
    with mark:      # the lock is held until the pieces are read: no update changes the files before that
        try:
            wait_for_lock(mark, deadline)
            results = results_of_semble(query, clone, deadline)
        except TimeoutError:
            raise NoSearch(failure('it did not end in time')) from None
        except SembleFailed as exc:
            raise NoSearch(failure(exc)) from None
        places = [place for result in results[:MOST_PLACES] if (place := place_in(clone, *result))]
    if not places:
        return 'The search found no place in the code for this text.'
    return '\n\n'.join(['Places in clone/, the best one first, each with its path there and its lines:', *places])


def results_of_semble(query, clone, deadline):
    try:
        return run_semble(query, clone, MOST_PLACES, deadline)
    except TimeoutError:        # it is an OSError too
        raise
    except (KeyError, OSError):     # no account for this user, or no place for a temporary folder
        raise SembleFailed('semble could not be run on this machine') from None


def can_be_given_to_a_program(text):
    if re.search('[\0\ud800-\udfff]', text):        # half of a pair, which has no UTF-8
        return False
    try:
        os.fsencode(text)
    except UnicodeEncodeError:      # the encoding of the login has no such character
        return False
    return True


def failure(reason):
    return f'The search did not work, as {reason}: go on with your own search.'


def place_in(clone, path, first_line, last_line):
    """The words for this place, or None when the Analyst does not get it."""
    file = clone / path
    if not (file.is_file() and file.resolve() == file and file.is_relative_to(clone)):      # so no link on the way
        return None
    path = file.relative_to(clone)
    if any(path.match(name) for name in KEY_FILE_NAMES):
        return None
    lines = file.read_text(encoding='utf-8', errors='replace').split('\n')      # as semble reads and counts them
    if not lines[-1]:       # after the last newline there is no line
        lines.pop()
    if not 1 <= first_line <= last_line <= len(lines):
        return None
    piece = lines[first_line - 1:last_line][:MOST_LINES]
    return '\n'.join([f'{path}:{first_line}-{last_line}', *piece])
