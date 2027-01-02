"""Stands in for Claude Code and Codex where they keep their conversations: writes files of the same form."""
import json
from datetime import datetime
from pathlib import Path

CONTENT = 'made-up content'


def write_lines(path, *entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(entry) + '\n' for entry in entries))


def write_claude_code_file(cfg, session_id, workdir, *times):
    """A conversation with an entry at each of these times."""
    folder = str(workdir).replace('/', '-').replace(' ', '-')
    write_lines(Path(cfg['conversation_folders']['claude_code'], folder, f'{session_id}.jsonl'), {'type': 'mode'},
                *({'type': 'user', 'timestamp': time, 'cwd': str(workdir)} for time in times))


def write_codex_file(cfg, session_id, workdir, began, *times):
    """A conversation that began at `began`, with its first message and so its file at the first of these times."""
    session = {'id': session_id, 'timestamp': began, 'cwd': str(workdir)}
    write_lines(Path(cfg['conversation_folders']['codex'], '2026', '01', '02', f'rollout-x-{session_id}.jsonl'),
                {'timestamp': times[0], 'type': 'session_meta', 'payload': session},
                *({'timestamp': time, 'type': 'event_msg'} for time in times))


def claude_code_entry(time, message_id, model, model_tokens, cache_write_1h=None):
    """A message at 03:<time>; `model_tokens` are its input, cache writes, cache reads and output."""
    fields = ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens', 'output_tokens')
    usage = dict(zip(fields, model_tokens))
    if cache_write_1h is not None:
        usage['cache_creation'] = {'ephemeral_1h_input_tokens': cache_write_1h}
    return {'type': 'assistant', 'timestamp': f'2026-01-02T03:{time}Z',
            'message': {'id': message_id, 'model': model, 'content': CONTENT, 'usage': usage}}


def claude_code_block(time, entry_type, **block):
    return {'type': entry_type, 'timestamp': f'2026-01-02T03:{time}Z', 'message': {'content': [block]}}


def claude_code_tool_use(time, call_id, name='Bash', entry_type='assistant', **tool_input):
    return claude_code_block(time, entry_type, type='tool_use', id=call_id, name=name, input=tool_input)


def codex_item(made_at, item_type, **fields):
    """An item whose call was made at 03:<made_at>. It was over only at 03:20."""
    made_at_ms = int(datetime.fromisoformat(f'2026-01-02T03:{made_at}Z').timestamp() * 1000)
    return {'type': 'event_msg', 'timestamp': '2026-01-02T03:20:00.000Z', 'payload': {
        'type': 'item_completed', 'started_at_ms': made_at_ms, 'item': {'type': item_type, **fields}}}


def codex_command(made_at, line, status='failed', exit_code=1, **fields):
    return codex_item(made_at, 'CommandExecution', command=['/bin/bash', '-lc', line], status=status,
                      exit_code=exit_code, **fields)
