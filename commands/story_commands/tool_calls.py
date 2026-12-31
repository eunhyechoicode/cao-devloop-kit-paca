"""How many tool calls a session of Claude Code or Codex made, and how often it executed each program of TOOL_ROLES,
from its conversation files. Only the counts are given back, never a text. Library only.

Seen in Claude Code 2.1 and Codex 0.180:

  Claude Code   writes a call as a `tool_use` block of an `assistant` entry, a shell command as the `command` in the
                input of `Bash`. The `tool_result` block, in a later `user` entry, has `is_error` when the call failed.
                Entries of other types can repeat both blocks.
  Codex         writes an `item_completed` for each call that is over, with when it was made in `started_at_ms`; a shell
                command is a `CommandExecution` with bash, -lc and the line. Its own calls are not counted: `exec` is a
                small program that can make several calls or none, or run a function that an earlier one stored, and
                `wait`, or a `write_stdin` inside `exec`, only waits. Neither of these two gets an item, nor does a
                command that never ended. Commands and MCP calls say that they failed, a web search does not.

A program is executed when it is the first word of a command of the line, with or without its folder, after assignments
and words such as `do` or `!`. The count misses one that another program starts (`timeout 60 semble`), one in quotes,
also in "$(...)", and each further round of a loop. It takes a name for a program where it begins an array or a pattern.
"""
import re
from collections import Counter, namedtuple
from datetime import UTC, datetime
from os.path import basename

from commands.story_commands.model_tokens import entries_in_files
from shared.settings import TOOL_ROLES
from shared.story.records import not_recorded
from shared.team.conversation_files import files_of_session
from shared.team.roles import Provider
from shared.team.story_sessions import is_matched

ToolCall = namedtuple('ToolCall', 'time shell_line failed')     # `failed` is None where the tool does not say it

# The items of Codex that are a call of a tool. The first three were seen; the others are named in Codex itself.
CODEX_TOOL_CALL_ITEMS = ('CommandExecution', 'McpToolCall', 'Extension', 'FileChange', 'WebSearch', 'ImageView',
                         'ImageGeneration', 'DynamicToolCall', 'CollabAgentToolCall')

HERE_DOCUMENT = re.compile(r'''<<-?[ \t]*['"\\]?([\w.-]+)['"]?(.*)\n(?:.*\n)*?\t*\1$''', re.MULTILINE)
QUOTED_OR_COMMENT = re.compile(r'''\\.|'[^']*'|"(?:\\.|[^"\\])*"|(?<!\S)#.*''')
FIRST_WORD = re.compile(r'''(?:^|[;&|()`\n])\s*
                            (?:(?:\w+=[^\s;&|()`]*|if|then|elif|else|while|until|do|time|!|\{)\s+)*
                            ([^\s;&|()`]+)''', re.VERBOSE)


def count_tool_calls(cfg, session):
    """{'calls', 'failed_calls', '<program>_executions': their number} of an entry of the record's `sessions`, from its
    start to before its end, or else not_recorded() with the reason."""
    if not is_matched(session):
        return session['session_id']
    paths = files_of_session(cfg, session['provider'], session['session_id'])
    if not paths:
        return not_recorded('the session has no conversation file')
    is_codex = session['provider'] == Provider.CODEX
    read_calls = read_codex_calls if is_codex else read_claude_code_calls
    start, end = (time and datetime.fromisoformat(time) for time in (session['start'], session['end']))
    calls = [call for call in read_calls(paths) if start <= call.time and (not end or call.time < end)]
    executed = Counter(program for call in calls for program in executed_programs(call.shell_line))
    return {'calls': len(calls),
            'failed_calls': not_recorded('Codex does not mark each call that failed') if is_codex
            else sum(call.failed for call in calls),
            **{f'{program}_executions': executed[program] for program in TOOL_ROLES}}


def read_claude_code_calls(paths):
    calls, failed = {}, set()
    for entry in entries_in_files(paths):
        content = entry['message']['content'] if entry.get('type') in ('assistant', 'user') else ()
        for block in content if isinstance(content, list) else ():
            if block['type'] == 'tool_use':
                shell_line = block['input'].get('command', '') if block['name'] == 'Bash' else ''
                calls[block['id']] = datetime.fromisoformat(entry['timestamp']), shell_line
            if block['type'] == 'tool_result' and block.get('is_error'):
                failed.add(block['tool_use_id'])
    return [ToolCall(*call, call_id in failed) for call_id, call in calls.items()]


def read_codex_calls(paths):
    for entry in entries_in_files(paths):
        payload = entry.get('payload') or {}
        item = payload['item'] if payload.get('type') == 'item_completed' else {}
        if item.get('type') in CODEX_TOOL_CALL_ITEMS:
            shell_line = item['command'][-1] if item['type'] == 'CommandExecution' else ''
            yield ToolCall(datetime.fromtimestamp(payload['started_at_ms'] / 1000, UTC), shell_line, None)


def executed_programs(shell_line):
    """The name of the program of each command in the line."""
    line = HERE_DOCUMENT.sub(r'\2', shell_line.replace('\\\n', ' '))
    return [basename(word) for word in FIRST_WORD.findall(QUOTED_OR_COMMENT.sub('_', line))]
