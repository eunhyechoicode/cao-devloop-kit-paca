"""Writes why a program ended into the file that its start names for it, such as when nobody sees what it prints.
Library only."""
import os
import traceback
from contextlib import suppress

from shared.leaks import PRIVATE_KEY_BLOCK, SECRET_KINDS, scan_text
from shared.write_file import write_in_one_step

FILE_VARIABLE = 'DEVLOOP_WHY_PROGRAM_ENDED_FILE'    # the environment variable that names the file
MAX_LINES = 20      # the file gets so many of the last lines: the last calls of a traceback, and its error


def note_why_program_ended(main):
    """The main() of a program, which prints and ends as without this. When FILE_VARIABLE names a file, that file gets
    the last lines about the end. An end by a signal or without words leaves none, and a file that is there stays."""
    def main_with_note():
        try:
            return main()
        except BaseException as end:
            end.__traceback__ = end.__traceback__.tb_next       # Python prints it without a line about this function
            file, text = os.environ.get(FILE_VARIABLE), why_program_ended(end)
            if file and text:
                with suppress(OSError, UnicodeEncodeError):     # the program ends the same when nothing can be written
                    write_in_one_step(file, last_lines_without_secrets(text), 0o600)
            raise
    return main_with_note


def why_program_ended(end):
    """The words of sys.exit(), or the traceback of a crash. None for Ctrl-C, which is a signal, and for a bare code."""
    if isinstance(end, KeyboardInterrupt):
        return None
    if isinstance(end, SystemExit):
        return end.code if isinstance(end.code, str) else None
    return ''.join(traceback.format_exception(end))


def last_lines_without_secrets(text):
    """The secrets go first: in the last lines alone, the rest of a private key would have no BEGIN to know it by."""
    text = PRIVATE_KEY_BLOCK.sub(r'\1', text)       # its BEGIN stays, by which scan_text() finds the line
    secret = {number for kind, number in scan_text(text) if kind in SECRET_KINDS}
    lines = [line for number, line in enumerate(text.splitlines(), 1) if number not in secret]
    return ''.join(f'{line}\n' for line in lines[-MAX_LINES:])
