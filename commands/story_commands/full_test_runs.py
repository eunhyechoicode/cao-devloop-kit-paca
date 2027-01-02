"""Did a shell line have a full test run: one of `full_test_commands` in the settings, word for word. Library only.

Only a line of the plain form (shared/full_test_commands.py) has a run, and only when each of its commands is a listed
one, only reads or is a `cd`: any other one could be a word of the shell that keeps the rest from running. What stands
behind a `&&` or a `||` may not run, and a line can be stopped halfway. What is not known to have run is none, so the
number can be too low.

A line counts once, however many of its commands are a listed one: a listed one such as `. ./check.sh` can end the shell
with success, and nothing shows then that the next one never started. At least one of them ran all the same.
"""
import re
import shlex

from commands.story_commands.tool_call_kinds import (KEYS_OF_ENDED_COMMAND, is_reading_command,
                                                     is_result_of_ended_command)
from shared.full_test_commands import PLAIN_COMMAND, can_match_a_command, plain_commands, words_of_command
from shared.settings_check import errors_and_empty
from shared.story.records import not_recorded

# A word that means the same with and without its quotes. The quotes of any other one stay when two words are compared.
WORD_THAT_NEEDS_NO_QUOTES = re.compile(r"""[\w./:@%+, '"-]+""")
ERROR_WITH_EXIT_CODE = re.compile(r'Error: Exit code (\d+)(?!\S)')
# 126 and 127 say that a command was not started, the higher ones that a signal ended it.
HIGHEST_EXIT_CODE_OF_A_PROGRAM = 125


def why_not_measured(cfg):
    """The not_recorded() of the full test runs while the settings name no command of them, else None."""
    if errors_and_empty(cfg, 'full_test_commands')[0]:     # a person may have changed it since the Story was opened
        return not_recorded('full_test_commands in the settings is wrong: `bin/devloop workplace check` says where')
    if not cfg['full_test_commands']:
        return not_recorded('full_test_commands in the settings is empty')
    if not any(map(can_match_a_command, cfg['full_test_commands'])):
        return not_recorded('no text of full_test_commands in the settings can match a command: '
                            '`bin/devloop workplace check` says why')
    return None


def read_full_test_commands(cfg):
    """The words of each of them that can match a command."""
    if why_not_measured(cfg):
        return []
    return [words_to_compare(*plain_commands(text)) for text in cfg['full_test_commands'] if can_match_a_command(text)]


def words_to_compare(command):
    return [''.join(shlex.split(word)) if WORD_THAT_NEEDS_NO_QUOTES.fullmatch(word) else word
            for word in words_of_command(command)]


def has_full_test_run(shell_line, full_test_commands, has_succeeded, output):
    """Of a line that was started. `has_succeeded` is whether it ended with the exit code 0. Only with a pipe the output
    is asked too: the exit code is then that of the last program, also when the shell could not start the first."""
    if not all(is_known_command(command, full_test_commands) for command in plain_commands(shell_line)):
        return False
    runs = [words for command in commands_that_ran(shell_line, has_succeeded)
            if (words := words_to_compare(command)) in full_test_commands]
    if has_pipe(shell_line):
        return any(not says_that_shell_could_not_start(program, output) for program, *_ in runs)
    return bool(runs)


def has_pipe(shell_line):
    """Of the plain form: a `|` between two commands, and not one in quotes or a `||`."""
    return '|' in map(str.strip, PLAIN_COMMAND.split(shell_line))


def says_that_shell_could_not_start(program, output):
    """Has the output such a message of bash or zsh? It begins a line with the name of the shell, and zsh calls itself
    `(eval)` in Claude Code. bash names the program next, before the reason. zsh names it at the end, or next when the
    interpreter of a script is not there. (Seen in bash 5.2 and in the source of zsh 5.9.)"""
    name = re.escape(program)
    return bool(re.search(rf'^(?:(?:/\S*/)?bash: (?:line \d+: )?{name}: '
                          rf'|(?:(?:/\S*/)?zsh|\(eval\)):(?:\d+:)? (?:{name}: |.*: {name}$))', output, re.MULTILINE))


def is_known_command(command, full_test_commands):
    words = words_to_compare(command)
    is_cd = words[0] == 'cd' and len(words) == 2
    return is_cd or words in full_test_commands or is_reading_command(*shlex.split(command))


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
    found = isinstance(result, str) and ERROR_WITH_EXIT_CODE.match(result)
    return bool(found) and is_exit_code_of_program(int(found[1]))


def output_of(result):
    """Of a command for which was_started() is true. When it failed, its output stands behind the exit code."""
    return f"{result['stdout']}\n{result.get('stderr')}" if isinstance(result, dict) else result


def is_exit_code_of_program(exit_code):
    return isinstance(exit_code, int) and 0 <= exit_code <= HIGHEST_EXIT_CODE_OF_A_PROGRAM


def has_exit_code_0(result):
    """Claude Code gives some other exit codes, such as the 1 of a grep without a match, in words instead."""
    return (isinstance(result, dict) and is_result_of_ended_command(result)
            and not result.get('returnCodeInterpretation') and not result.get('exitMeaning'))
