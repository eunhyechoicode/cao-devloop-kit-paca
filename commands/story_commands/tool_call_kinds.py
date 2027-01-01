"""May a tool call of Claude Code have changed something, and was it over with its result? What is not known to read may
have changed something, and what is not known to be over goes on. Library only.

Seen in Claude Code 2.1.358 and its documentation:

  Background    The result of a shell command that runs in the background, from its start or since its timeout, has a
                `backgroundTaskId` in the `toolUseResult` of its entry. A call of an MCP server that takes long moves
                there too, and only the text of its result says so. An agent, a monitor or a skill can go on as well.
  Waiting       To ask how a command in the background goes, Claude Code reads its output file, <folder of the
                session>/tasks/<task id>.output, with Read or with `cat` or `tail` in Bash, or calls Bash with
                `wait <task id>`, which the result of a command that was moved at its timeout offers. The command can be
                one from before a `/clear`, which is in no file of the session.
  grep          is a function that starts ugrep, which has options that start a program or write a file.
  git           writes its index in `git diff` and `git status`, and starts programs that its configuration names in
                these and in `log`, `show`, `blame` and `ls-files`. The line shows none of this. `rev-parse` starts one
                too, for `--help` or a name with a `:`.
  WebFetch      sends a request to any address, which can change something there.

What a program leaves running without a `&` in the line, such as `tmux new -d`, is not seen.
"""
import json
import re
import shlex
from enum import StrEnum


class ToolCallKind(StrEnum):
    READS = 'reads'
    MAY_HAVE_CHANGED_SOMETHING = 'may_have_changed_something'
    ONLY_WAITS = 'only_waits'


READING_TOOLS = frozenset(('Glob', 'Grep', 'Read', 'ToolSearch', 'WebSearch'))
TOOLS_OVER_WITH_THEIR_RESULT = READING_TOOLS | {'Edit', 'NotebookEdit', 'Write'}
# None of these has an option that writes or starts a program.
READING_PROGRAMS = frozenset(('cat', 'echo', 'head', 'ls', 'pwd', 'tail', 'wc'))
# The only arguments with which `git rev-parse` is known to read.
GIT_REV_PARSE_ARGUMENTS = frozenset(('HEAD', '--abbrev-ref', '--short', '--show-toplevel', '--verify'))
# An argument of grep: one of these options, or no option. A file name in place of a * can be an option.
GREP_ARGUMENT = re.compile(r'''--|-[ABCEFHLPRcefhilnoqrsvwx\d]+|--(?:include|exclude|exclude-dir)=.*
                               |(?![-*?[]).*''', re.DOTALL | re.VERBOSE)
# A line of commands with nothing but words, what stands between commands, and output that is thrown away.
WORD = r'''(?:[\w./:=@%+,~^*?[\]-]|\\[^\n]|'[^']*'|"(?:[^"$`\\]|\\[^\n])*")++'''
NO_OUTPUT = r'(?:2>&1|[12]?>[ \t]?/dev/null)'
COMMAND = re.compile(rf'{WORD}(?:[ \t]+(?:{NO_OUTPUT}|{WORD}))*+')
LINE_OF_COMMANDS = re.compile(rf'\s*{COMMAND.pattern}(?:[ \t]*(?:&&|\|\|?|[;\n])[ \t\n]*{COMMAND.pattern})*+[\s;]*')
RUNS_IN_BACKGROUND = re.compile(r'(?<![&|<>])&(?![&>])')
WAIT_FOR_TASK = re.compile(r'\s*wait [\w-]+\s*')
OUTPUT_FILE_OF_TASK = re.compile(r'/tasks/[^/]+\.output$')
# An argument of cat or tail that is no file: an option, its number, or output that is thrown away.
NO_FILE = re.compile(r'-.*|\+?\d\w*|2>&1|[12]?>|(?:[12]?>)?/dev/null')


def kind_of_call(tool, tool_input):
    if only_waits(tool, tool_input):
        return ToolCallKind.ONLY_WAITS
    if tool in READING_TOOLS or (tool == 'Bash' and is_reading_line(tool_input.get('command', ''))):
        return ToolCallKind.READS
    return ToolCallKind.MAY_HAVE_CHANGED_SOMETHING


def only_waits(tool, tool_input):
    if tool == 'Read':
        path = tool_input.get('file_path')      # in a call that failed it can be something else than a text
        return isinstance(path, str) and bool(OUTPUT_FILE_OF_TASK.search(path))
    shell_line = tool_input.get('command', '') if tool == 'Bash' else ''
    return bool(WAIT_FOR_TASK.fullmatch(shell_line)) or only_shows_output_file(shell_line)


def only_shows_output_file(shell_line):
    """Whether the line is one `cat` or `tail` of the output file of a task, and nothing else."""
    command = shell_line.strip(' \t\n;')
    if not COMMAND.fullmatch(command):
        return False
    program, *arguments = shlex.split(command)
    files = [argument for argument in arguments if not NO_FILE.fullmatch(argument)]
    return program in ('cat', 'tail') and bool(files) and all(map(OUTPUT_FILE_OF_TASK.search, files))


def is_reading_line(shell_line):
    return bool(LINE_OF_COMMANDS.fullmatch(shell_line)) and all(
        is_reading_command(*shlex.split(command)) for command in COMMAND.findall(shell_line))


def is_reading_command(program, *arguments):
    if program == 'git':
        return arguments[:1] == ('rev-parse',) and GIT_REV_PARSE_ARGUMENTS.issuperset(arguments[1:])
    if program == 'grep':
        return all(map(GREP_ARGUMENT.fullmatch, arguments))
    return program in READING_PROGRAMS


def goes_on_after_result(tool, tool_input, entry, tool_result):
    """`entry` is the one with this `tool_result` block."""
    if tool == 'Bash':
        result = entry.get('toolUseResult')
        return result is None or 'backgroundTaskId' in result or bool(
            RUNS_IN_BACKGROUND.search(tool_input.get('command', '')))
    if tool.startswith('mcp__'):
        return 'background' in json.dumps(tool_result)
    return tool not in TOOLS_OVER_WITH_THEIR_RESULT
