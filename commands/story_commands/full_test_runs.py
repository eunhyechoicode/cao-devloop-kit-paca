"""Which commands of a shell line were a full test run: one of `full_test_commands` in the settings, word for word.
Library only.

Only what the line shows is a run. Not every command of a line has to run: what stands behind a `&&` or a `||`, or in an
`if`, may not, and a line can be stopped halfway. What is not known to have run is none, so the number can be too low.
"""
import re
import shlex

from commands.story_commands.tool_call_kinds import (COMMAND, NO_OUTPUT, WORD, is_reading_command,
                                                     is_result_of_ended_command, split_into_commands)
from shared.settings_check import errors_and_empty
from shared.story.records import not_recorded

WORD_OR_NO_OUTPUT = re.compile(rf'{NO_OUTPUT}|{WORD}')
# In a word with one of these the quotes can change what it means, so they stay when two words are compared.
SIGN_WITH_A_MEANING = re.compile(r'[*?[\]~=\\]')
# The words of bash that can decide whether the other commands of the line run, or what they are.
WORDS_OF_CONTROL = frozenset((
    'if', 'then', 'elif', 'else', 'fi', 'case', 'esac', 'for', 'select', 'while', 'until', 'do', 'done', 'function',
    'time', 'coproc', '.', 'alias', 'break', 'builtin', 'command', 'continue', 'enable', 'eval', 'exec', 'exit', 'kill',
    'logout', 'return', 'set', 'shopt', 'source', 'suspend', 'trap'))


def why_not_measured(cfg):
    """The not_recorded() of the full test runs while the settings name no command of them, else None."""
    if errors_and_empty(cfg, 'full_test_commands')[0]:     # a person may have changed it since the Story was opened
        return not_recorded('full_test_commands in the settings is wrong: `bin/devloop workplace check` says where')
    return None if cfg['full_test_commands'] else not_recorded('full_test_commands in the settings is empty')


def read_full_test_commands(cfg):
    """The words of each of them. One that is not a single command that is known as a whole is left out."""
    if why_not_measured(cfg):
        return []
    return [words_to_compare(command) for command in cfg['full_test_commands'] if len(split_into_commands(command)) == 1]


def words_to_compare(command):
    """Without the output that is thrown away, which is no word."""
    words = [found[0] for found in WORD_OR_NO_OUTPUT.finditer(command.strip())
             if not re.fullmatch(NO_OUTPUT, found[0])]
    return [word if SIGN_WITH_A_MEANING.search(word) else ''.join(shlex.split(word)) for word in words]


def count_full_test_runs(shell_line, full_test_commands, has_succeeded):
    """Of a line that was started. `has_succeeded` is whether it ended with the exit code 0."""
    return sum(words_to_compare(command) in full_test_commands
               for command in commands_that_ran(shell_line, has_succeeded))


def commands_that_ran(shell_line, has_succeeded):
    """Those that are known to have run. The first one did, with what it is piped into. After a success the others did
    too, but behind a `&&` only those in the last part of the line, whose exit code is that of the line."""
    commands = split_into_commands(shell_line)
    if not commands or any(program_of(words) in WORDS_OF_CONTROL for words in commands):
        return []
    parts, end, has_or = [], 0, False       # parts of pipelines of commands
    for found in COMMAND.finditer(shell_line):
        sign = shell_line[end:found.start()].strip()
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


def program_of(words):
    return next((word for word in words if '=' not in word), '')       # with = it only assigns


def only_tests_and_reads(shell_line, full_test_commands):
    """Is at least one command of the line a full test run, and does each other one only read?"""
    are_tests = [words_to_compare(found[0]) in full_test_commands for found in COMMAND.finditer(shell_line)]
    commands = split_into_commands(shell_line)
    return bool(commands) and any(are_tests) and all(
        is_test or is_reading_command(*words) for is_test, words in zip(are_tests, commands, strict=True))


def was_started(result):
    """`result` is the `toolUseResult` of a shell command of Claude Code. One that was refused has another text."""
    return isinstance(result, dict) and 'stdout' in result or is_result_of_ended_command(result)


def has_exit_code_0(result):
    """Claude Code gives some other exit codes, such as the 1 of a grep without a match, in words instead."""
    return (isinstance(result, dict) and is_result_of_ended_command(result)
            and not result.get('returnCodeInterpretation') and not result.get('exitMeaning'))
