"""Which commands of a shell line were a full test run: one of `full_test_commands` in the settings, word for word.
Library only.

Only a line of the plain form below has a run, and only a listed text that is one command of this form can match. Not
every command of a line has to run: what stands behind a `&&` or a `||` may not, and a line can be stopped halfway. What
is not known to have run is none, so the number can be too low.
"""
import re
import shlex

from commands.story_commands.tool_call_kinds import (KEYS_OF_ENDED_COMMAND, NO_OUTPUT, is_reading_command,
                                                     is_result_of_ended_command)
from shared.settings_check import errors_and_empty
from shared.story.records import not_recorded

# Commands of a bare program name and plain or quoted words, with one sign or a new line between two of them.
PLAIN_WORD = r"""(?:[\w./:=@%+,~^*?[\]-]|'[^']*'|"[^"$`\\]*")++"""
PLAIN_COMMAND = re.compile(rf'([\w./+-]++)(?:[ \t]+(?:{NO_OUTPUT}|{PLAIN_WORD}))*+')
PLAIN_LINE = re.compile(rf'[ \t\n]*{PLAIN_COMMAND.pattern}(?:[ \t]*(?:&&|\|\|?|[;\n])[ \t\n]*{PLAIN_COMMAND.pattern})*+'
                        r'[ \t]*;?[ \t\n]*')
WORD_OR_NO_OUTPUT = re.compile(rf'{NO_OUTPUT}|{PLAIN_WORD}')
# In a word with one of these the quotes can change what it means, so they stay when two words are compared.
SIGN_WITH_A_MEANING = re.compile(r'[*?[\]~=\\]')
# The words of bash that can decide whether the other commands of the line run, or what they are.
WORDS_OF_CONTROL = frozenset((
    'if', 'then', 'elif', 'else', 'fi', 'case', 'esac', 'for', 'select', 'while', 'until', 'do', 'done', 'function',
    'time', 'coproc', '.', 'alias', 'break', 'builtin', 'command', 'continue', 'enable', 'eval', 'exec', 'exit', 'fc',
    'fg', 'hash', 'jobs', 'kill', 'logout', 'mapfile', 'readarray', 'return', 'set', 'shopt', 'source', 'suspend',
    'trap', 'ulimit'))


def why_not_measured(cfg):
    """The not_recorded() of the full test runs while the settings name no command of them, else None."""
    if errors_and_empty(cfg, 'full_test_commands')[0]:     # a person may have changed it since the Story was opened
        return not_recorded('full_test_commands in the settings is wrong: `bin/devloop workplace check` says where')
    return None if cfg['full_test_commands'] else not_recorded('full_test_commands in the settings is empty')


def read_full_test_commands(cfg):
    """The words of each of them. A text that is not one command of the plain form is left out."""
    if why_not_measured(cfg):
        return []
    return [words_to_compare(*found) for text in cfg['full_test_commands'] if len(found := plain_commands(text)) == 1]


def plain_commands(shell_line):
    """The text of each command, or none when the line is not of the plain form or has a word of control."""
    if not PLAIN_LINE.fullmatch(shell_line):
        return []
    found = list(PLAIN_COMMAND.finditer(shell_line))
    return [] if any(command[1] in WORDS_OF_CONTROL for command in found) else [command[0] for command in found]


def words_to_compare(command):
    """Without the output that is thrown away, which is no word."""
    words = [word for word in WORD_OR_NO_OUTPUT.findall(command) if not re.fullmatch(NO_OUTPUT, word)]
    return [word if SIGN_WITH_A_MEANING.search(word) else ''.join(shlex.split(word)) for word in words]


def count_full_test_runs(shell_line, full_test_commands, has_succeeded):
    """Of a line that was started. `has_succeeded` is whether it ended with the exit code 0."""
    return sum(words_to_compare(command) in full_test_commands
               for command in commands_that_ran(shell_line, has_succeeded))


def commands_that_ran(shell_line, has_succeeded):
    """Those that are known to have run. The first one did, with what it is piped into. After a success the others did
    too, but behind a `&&` only those in the last part of the line, whose exit code is that of the line."""
    if not plain_commands(shell_line):
        return []
    parts, end, has_or = [], 0, False       # parts of pipelines of commands
    for found in PLAIN_COMMAND.finditer(shell_line):
        sign = shell_line[end:found.start()].strip(' \t\n')
        if not parts or sign in ('', ';'):
            parts.append([[]])
        elif sign != '|':
            parts[-1].append([])
        parts[-1][-1].append(found[0])
        has_or, end = has_or or sign == '||', found.end()
    if not has_succeeded or has_or:
        return parts[0][0]
    return [*(command for part in parts[:-1] for command in part[0]),
            *(command for pipeline in parts[-1] for command in pipeline)]


def only_tests_and_reads(shell_line, full_test_commands):
    """Is at least one command of the line a full test run, and does each other one only read?"""
    commands = plain_commands(shell_line)
    others = [command for command in commands if words_to_compare(command) not in full_test_commands]
    return len(others) < len(commands) and all(is_reading_command(*shlex.split(command)) for command in others)


def begins_with_full_test_run(shell_line, full_test_commands):
    """If not, the first one started later than the line."""
    return any(words_to_compare(command) in full_test_commands for command in plain_commands(shell_line)[:1])


def was_started(result):
    """`result` is the `toolUseResult` of a shell command of Claude Code, here one that ended, was interrupted or is in
    the background. One that was refused has another text."""
    if isinstance(result, dict):
        return 'stdout' in result and (KEYS_OF_ENDED_COMMAND | {'backgroundTaskId'}).issuperset(result)
    return is_result_of_ended_command(result)


def has_exit_code_0(result):
    """Claude Code gives some other exit codes, such as the 1 of a grep without a match, in words instead."""
    return (isinstance(result, dict) and is_result_of_ended_command(result)
            and not result.get('returnCodeInterpretation') and not result.get('exitMeaning'))
