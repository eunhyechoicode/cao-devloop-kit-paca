"""How many tool calls a session of Claude Code or Codex made, how many of them repeated an earlier one, and how often
it executed each program of TOOL_ROLES, from its conversation files. Only the counts are given back, never a text.
Library only.

Seen in Claude Code 2.1 and Codex 0.180:

  Claude Code   writes a call as a `tool_use` block of an `assistant` entry, a shell command as the `command` in the
                input of `Bash`. The `tool_result` block, in a later `user` entry, has `is_error` when the call failed.
                Entries of other types can repeat both blocks.
  Codex         writes an `item_completed` for each call that is over, with when it was made in `started_at_ms`; a shell
                command is a `CommandExecution` with bash, -lc and the line. Its own calls are not counted: `exec` is a
                small program that can make several calls or none, or run a function that an earlier one stored, and
                `wait`, or a `write_stdin` inside `exec`, only waits. Neither of these two gets an item, nor does a
                command that never ended. Commands and MCP calls say that they failed, a web search does not.
                What a command wrote is in its `aggregated_output`.

A program is executed when it is the first word of a command of the line or of a "$(...)" in it, with or without quotes
and its folder, after assignments and words such as `do` or `!`. `devloop agentsview`, the kit's own command for a look,
is an execution of agentsview; no other command of devloop counts. The count misses one that another program starts
(`timeout 60 semble`), one in a here-document or in backticks in double quotes, one whose quoted path has a space, and
each further round of a loop. It also counts a command that the line has but never reaches, as after `||`, and takes a
name for a program where it begins a pattern of `case`, where it follows a `$(...)` without quotes, and after a sign
such as `;` in the inner quotes of "$(... "...")".

A call is repeated when it has the same tool and the same whole input as an earlier one of the session, and no call that
may have changed something lies between the two. It is at least so many: what is not known to only read may have changed
something (tool_call_kinds.py), and a call with no known end does so until the session ends. An agent and a call of an
MCP server are such calls, so none is counted after the first of them. Nor is one that may ask how a command goes. For
Codex it is not measured: a command that never ended is in no item, so its files cannot show that nothing changed.

A full test run (full_test_runs.py) is without a change when it follows another one and no call that may have changed
something lies between the two. For this number alone a line of full test runs and commands that only read is no change.
"""
import hashlib
import json
import re
from collections import Counter, namedtuple
from datetime import UTC, datetime
from enum import StrEnum
from operator import attrgetter
from os.path import basename

from commands.story_commands.full_test_runs import (begins_with_full_test_run, has_exit_code_0, has_full_test_run,
                                                    is_exit_code_of_program, only_tests_and_reads, output_of,
                                                    read_full_test_commands, was_started, why_not_measured)
from commands.story_commands.tool_call_kinds import (goes_on_after_result, may_ask_about_task,
                                                     may_have_changed_something, shell_line_of_bash)
from shared.settings import TOOL_ROLES
from shared.story.records import not_recorded
from shared.team.conversation_files import entries_of, files_of_session
from shared.team.roles import Provider
from shared.team.story_sessions import is_matched

# `executions` has how often it executed each program of TOOL_ROLES; `failed` is None where the tool does not say it.
# `input_digest` is the same for two calls with the same tool and input, and `over` is when the call ended. These and
# the two questions of tool_call_kinds.py are None for Codex.
ToolCall = namedtuple('ToolCall', 'time executions failed input_digest may_have_changed_something may_ask_about_task '
                                  'over has_full_test_run only_tests_and_reads begins_with_full_test_run',
                      defaults=(None, None, None, None, False, False, False))
NEVER_OVER = datetime.max.replace(tzinfo=UTC)


class CodexToolCallItem(StrEnum):
    """The items of Codex that are a call of a tool. The first three were seen; the others are named in Codex itself."""
    COMMAND_EXECUTION = 'CommandExecution'
    MCP_TOOL_CALL = 'McpToolCall'
    EXTENSION = 'Extension'
    FILE_CHANGE = 'FileChange'
    WEB_SEARCH = 'WebSearch'
    IMAGE_VIEW = 'ImageView'
    IMAGE_GENERATION = 'ImageGeneration'
    DYNAMIC_TOOL_CALL = 'DynamicToolCall'
    COLLAB_AGENT_TOOL_CALL = 'CollabAgentToolCall'


class CodexStatusOfRunCommand(StrEnum):
    """How a command of Codex that ran has ended. The third word of Codex, `declined`, is for one that never ran."""
    COMPLETED = 'completed'
    FAILED = 'failed'


HERE_DOCUMENT = re.compile(r'''<<-?[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|\\?([\w.-]+))(.*)\n
                               (?:.*\n)*?\t*(?:\1|\2|\3)$''', re.MULTILINE | re.VERBOSE)
# Its second group is a quoted text that is one word.
QUOTED_OR_COMMENT = re.compile(r'''\\.|(['"])([^\s;&|()`'"\\]+)\1|'[^']*'|"(?:\\.|[^"\\])*"|(?<!\S)#.*''')
SUBSTITUTED_COMMAND = re.compile(r'(?<=[^\\]\$\()[^()]*')
ARRAY = re.compile(r'=\([^()]*')
FIRST_WORD = re.compile(r'''(?:^|[;&|()`\n])\s*
                            (?:(?:\w+=[^\s;&|()`]*|if|then|elif|else|while|until|do|time|!|\{)\s+)*
                            (?:(?:[^\s;&|()`]*/)?devloop[ \t]+(?=agentsview(?:[\s;&|()`]|$)))?   # a look
                            ([^\s;&|()`]+)''', re.VERBOSE)
NO_END_OF_CODEX = 'Codex does not record a command that never ended'


def count_tool_calls(cfg, session):
    """The numbers of add_up_calls() for an entry of the record's `sessions`, from its start to before its end, or else
    not_recorded() with the reason."""
    if not is_matched(session):
        return session['session_id']
    paths = files_of_session(cfg, session['provider'], session['session_id'])
    if not paths:
        return not_recorded('the session has no conversation file')
    is_codex = session['provider'] == Provider.CODEX
    read_calls = read_codex_calls if is_codex else read_claude_code_calls
    start, end = (time and datetime.fromisoformat(time) for time in (session['start'], session['end']))
    calls_in_files = list(read_calls(paths, read_full_test_commands(cfg)))
    calls = [call for call in calls_in_files if start <= call.time and (not end or call.time < end)]
    return add_up_calls(cfg, calls, calls_in_files, is_codex)


def add_up_calls(cfg, calls=(), calls_in_files=(), is_codex=False):
    """{'calls', 'failed_calls', 'repeated_calls', 'full_test_runs', 'full_test_runs_without_change',
    '<program>_executions': their number}"""
    full_test_runs = sum(call.has_full_test_run for call in calls)
    executions = sum((call.executions for call in calls), Counter())
    return {'calls': len(calls),
            'failed_calls': not_recorded('Codex does not mark each call that failed') if is_codex
            else sum(call.failed for call in calls),
            'repeated_calls': not_recorded(NO_END_OF_CODEX) if is_codex and calls
            else count_repeated_calls(calls, calls_in_files),
            'full_test_runs': why_not_measured(cfg) or full_test_runs,
            'full_test_runs_without_change': why_not_measured(cfg) or (
                not_recorded(NO_END_OF_CODEX) if is_codex and full_test_runs > 1
                else count_full_test_runs_without_change(calls, calls_in_files)),
            **{f'{program}_executions': executions[program] for program in TOOL_ROLES}}


def count_repeated_calls(calls, calls_in_files):
    """Of `calls`, those of the session's time. What lies between two of them can be from before its start."""
    changes = [call for call in calls_in_files if call.may_have_changed_something]
    last_with_input, repeated = {}, 0
    for call in sorted(calls, key=attrgetter('time')):
        if call.may_ask_about_task:
            continue
        earlier = last_with_input.get(call.input_digest)
        if earlier and not any(lies_between(change, earlier, call) for change in changes):
            repeated += 1
        last_with_input[call.input_digest] = call
    return repeated


def count_full_test_runs_without_change(calls, calls_in_files):
    """A line that may have changed something has none, and the next run is none either."""
    changes = [call for call in calls_in_files if call.may_have_changed_something and not call.only_tests_and_reads]
    latest_start = lambda call: call.time if call.begins_with_full_test_run else call.over
    is_unchanged_until = lambda time, earlier, later: (
        earlier.only_tests_and_reads and later.only_tests_and_reads
        and not any(lies_between(change, earlier, later._replace(time=time)) for change in changes))
    earlier, without_change = None, 0
    for call in sorted((call for call in calls if call.has_full_test_run), key=attrgetter('time')):
        if earlier and is_unchanged_until(max(latest_start(earlier), latest_start(call)), earlier, call):
            without_change += 1
        earlier = call
    return without_change


def lies_between(change, earlier, later):
    """Also at the time of one of the two, as calls with the same time are in no known order. The earlier one itself
    does while it still runs: Claude Code can refuse to start the same command again until then."""
    if change is earlier:
        return change.over >= later.time
    return change is not later and change.time <= later.time and change.over >= earlier.time


def read_claude_code_calls(paths, full_test_commands=()):
    calls, failed, over, goes_on, results = {}, set(), {}, set(), {}
    for entry in all_entries_in_files(paths):
        content = entry['message']['content'] if entry.get('type') in ('assistant', 'user') else ()
        for block in content if isinstance(content, list) else ():
            if block['type'] == 'tool_use':
                calls[block['id']] = datetime.fromisoformat(entry['timestamp']), block['name'], block['input']
            if block['type'] == 'tool_result' and block.get('is_error'):
                failed.add(block['tool_use_id'])
            if block['type'] == 'tool_result' and block['tool_use_id'] in calls:
                over[block['tool_use_id']] = datetime.fromisoformat(entry['timestamp'])
                results[block['tool_use_id']] = entry.get('toolUseResult')
                if goes_on_after_result(*calls[block['tool_use_id']][1:], entry.get('toolUseResult')):
                    goes_on.add(block['tool_use_id'])
    for call_id, (time, tool, tool_input) in calls.items():
        shell_line, result = shell_line_of_bash(tool_input) if tool == 'Bash' else '', results.get(call_id)
        yield ToolCall(time, count_executions(shell_line), call_id in failed,
                       hashlib.sha256(json.dumps([tool, tool_input], sort_keys=True).encode()).digest(),
                       call_id in goes_on or may_have_changed_something(tool, tool_input),
                       may_ask_about_task(tool, tool_input),
                       NEVER_OVER if call_id in goes_on else over.get(call_id, NEVER_OVER),
                       was_started(result)
                       and has_full_test_run(shell_line, full_test_commands, has_exit_code_0(result),
                                             output_of(result)),
                       only_tests_and_reads(shell_line, full_test_commands),
                       begins_with_full_test_run(shell_line, full_test_commands))


def read_codex_calls(paths, full_test_commands=()):
    for entry in all_entries_in_files(paths):
        payload = entry.get('payload') or {}
        item = payload['item'] if payload.get('type') == 'item_completed' else {}
        if item.get('type') in CodexToolCallItem:
            shell_line = item['command'][-1] if item['type'] == CodexToolCallItem.COMMAND_EXECUTION else ''
            yield ToolCall(datetime.fromtimestamp(payload['started_at_ms'] / 1000, UTC), count_executions(shell_line),
                           None, has_full_test_run=is_shell_line_that_ran(item)
                           and has_full_test_run(shell_line, full_test_commands, item['exit_code'] == 0,
                                                 item.get('aggregated_output') or ''))


def is_shell_line_that_ran(item):
    shell, *options = item.get('command', [''])[:-1] or ['']
    return (basename(shell) == 'bash' and options == ['-lc'] and item.get('status') in CodexStatusOfRunCommand
            and is_exit_code_of_program(item.get('exit_code')))


def all_entries_in_files(paths):
    """A last line that is only half written yet is skipped. Any other that cannot be read is an error, as a call may
    stand in it."""
    for path in paths:
        with open(path, 'rb') as fh:
            for line in fh:
                yield from [json.loads(line)] if line.endswith(b'\n') else entries_of([line])


def count_executions(shell_line):
    return Counter(program for program in executed_programs(shell_line) if program in TOOL_ROLES)


def executed_programs(shell_line):
    """The name of the program of each command in the line."""
    line = HERE_DOCUMENT.sub(r'\4', shell_line.replace('\\\n', ' '))
    substituted = [command for found in QUOTED_OR_COMMENT.finditer(line) if found[0].startswith('"')
                   for command in SUBSTITUTED_COMMAND.findall(found[0])]
    line = ARRAY.sub('=_', QUOTED_OR_COMMENT.sub(lambda found: found[2] or '_', line))
    return [*(basename(word) for word in FIRST_WORD.findall(line) if '=' not in word),     # with = it only assigns
            *(program for command in substituted for program in executed_programs(command))]
