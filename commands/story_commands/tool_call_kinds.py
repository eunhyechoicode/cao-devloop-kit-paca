"""May a tool call of Claude Code have changed something, was it over with its result, and may it ask how a command
goes? Each question names what is known. What is not known may have changed something, goes on, and may ask. Library
only.

Seen in Claude Code 2.1.358 and its documentation:

  Background    The `toolUseResult` in the entry of a shell command that ended has only the KEYS_OF_ENDED_COMMAND, or is
                a text with the exit code. In the background, from its start or since its timeout, it has a
                `backgroundTaskId` too. A call of an MCP server that takes long moves to the background, and nothing in
                the result of another one shows that it ended. An agent, a monitor or a skill can go on as well.
  Waiting       To ask how a command in the background goes, Claude Code reads its output file, /tmp/<folders of the
                session>/tasks/<task id>.output, with Read or in Bash, or calls Bash with `wait <task id>`, which the
                result of a command that was moved at its timeout offers. The command can be one from before a `/clear`,
                which is in no file of the session.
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

from shared.full_test_commands import NO_OUTPUT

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
COMMAND = re.compile(rf'{WORD}(?:[ \t]+(?:{NO_OUTPUT}|{WORD}))*+')
LINE_OF_COMMANDS = re.compile(rf'\s*{COMMAND.pattern}(?:[ \t]*(?:&&|\|\|?|[;\n])[ \t\n]*{COMMAND.pattern})*+[\s;]*')
WAIT_FOR_TASK = re.compile(r'\s*wait [\w-]+\s*')
KEYS_OF_ENDED_COMMAND = frozenset((
    'stdout', 'stderr', 'interrupted', 'isImage', 'noOutputExpected', 'bashEditDiff', 'gitOperation', 'exitMeaning',
    'returnCodeInterpretation', 'persistedOutputPath', 'persistedOutputSize'))
# The signs with a `&` that start no job in the background, and what starts one in the syntax of the shell. A `&` right
# behind one of the first stays and is found.
SIGN_WITHOUT_JOB = re.compile(r'(?<!\S)(?:&&|2>&1)')
SIGN_OF_JOB = re.compile(r'&|\bcoproc\b|[<>]\(')
# The output file of a task, its folder, and the folder in which all of them are.
OUTPUT_OF_TASK = re.compile(r'\.output|\btasks\b(?!\.)|/tmp\b')
WAIT_OR_FILE_PATTERN = re.compile(r'\b(?:wait|sleep)\b|[*?[]')


def shell_line_of_bash(tool_input):
    """Empty when the `command` is missing or no text. An empty line executes nothing and is not known to only read, so
    it may have changed something."""
    command = tool_input.get('command')
    return command if isinstance(command, str) else ''


def may_have_changed_something(tool, tool_input):
    if tool == 'Bash':
        shell_line = shell_line_of_bash(tool_input)
        return not WAIT_FOR_TASK.fullmatch(shell_line) and not is_reading_line(shell_line)
    return tool not in READING_TOOLS


def may_ask_about_task(tool, tool_input):
    """Also a shell line that does something else too, or that is not known as a whole."""
    if OUTPUT_OF_TASK.search(json.dumps(tool_input)):
        return True
    if tool != 'Bash':
        return False
    commands = split_into_commands(shell_line_of_bash(tool_input))
    words = ' '.join(word for command in commands for word in command)
    return not commands or bool(OUTPUT_OF_TASK.search(words) or WAIT_OR_FILE_PATTERN.search(words))


def split_into_commands(shell_line):
    """The words of each command, without their quotes. None are given when the line is not known as a whole."""
    if not LINE_OF_COMMANDS.fullmatch(shell_line):
        return []
    return [shlex.split(command) for command in COMMAND.findall(shell_line)]


def is_reading_line(shell_line):
    commands = split_into_commands(shell_line)
    return bool(commands) and all(is_reading_command(*command) for command in commands)


def is_reading_command(program, *arguments):
    if program == 'git':
        return arguments[:1] == ('rev-parse',) and GIT_REV_PARSE_ARGUMENTS.issuperset(arguments[1:])
    if program == 'grep':
        return all(map(GREP_ARGUMENT.fullmatch, arguments))
    return program in READING_PROGRAMS


def goes_on_after_result(tool, tool_input, result):
    """`result` is the `toolUseResult` of the entry, None when it has none."""
    if tool == 'Bash':
        return not is_result_of_ended_command(result) or starts_job(shell_line_of_bash(tool_input))
    return tool not in TOOLS_OVER_WITH_THEIR_RESULT


def is_result_of_ended_command(result):
    if isinstance(result, dict):
        return 'stdout' in result and not result.get('interrupted') and KEYS_OF_ENDED_COMMAND.issuperset(result)
    return isinstance(result, str) and result.startswith('Error: Exit code ')


def starts_job(shell_line):
    """Whether the line can leave a job in the background. A line that goes on after a `\\` is one for the shell."""
    return bool(SIGN_OF_JOB.search(SIGN_WITHOUT_JOB.sub(' ', shell_line.replace('\\\n', ''))))
