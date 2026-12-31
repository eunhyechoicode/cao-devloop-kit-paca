"""Stands in for Claude Code and Codex where they keep their conversations: writes files of the same form."""
import json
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
