"""How many model tokens a session of Claude Code or Codex used, from its conversation files. Only the numbers, ids,
model names and times are taken out of them. Library only.

Seen in Claude Code 2.1 and Codex 0.180:

  Claude Code   writes a message as several entries, each with the usage of the whole message. Its input is without
                what was written to the cache or read from it.
  Codex         writes a `token_count` after each call, with the usage of that call in `last_token_usage`. Its input
                has both parts in it, what was read from the cache and what was written to it. The model is in the
                `turn_context` before it.
"""
from collections import namedtuple
from datetime import datetime

from shared.story.records import not_recorded
from shared.team.conversation_files import entries_of, files_of_session
from shared.team.roles import Provider
from shared.team.story_sessions import is_matched

# In both tools `input` is without the cache. What was written to the cache stays there for 5 minutes or for 1 hour.
ModelTokens = namedtuple('ModelTokens', 'input cache_write_5m cache_write_1h cache_read output')


def count_model_tokens(cfg, session):
    """{model: ModelTokens} of an entry of the record's `sessions`, from its start to before its end, or else
    not_recorded() with the reason."""
    if not is_matched(session):
        return session['session_id']
    paths = files_of_session(cfg, session['provider'], session['session_id'])
    if not paths:
        return not_recorded('the session has no conversation file')
    read_usage = read_codex_usage if session['provider'] == Provider.CODEX else read_claude_code_usage
    start, end = (time and datetime.fromisoformat(time) for time in (session['start'], session['end']))
    by_model = {}
    for time, model, usage in read_usage(paths):
        if start <= time and (not end or time < end):
            before = by_model.get(model, ModelTokens(0, 0, 0, 0, 0))
            by_model[model] = ModelTokens(*map(sum, zip(before, usage)))
    return by_model


def read_claude_code_usage(paths):
    """(time, model, ModelTokens) of each message, at the time of its first entry."""
    seen = set()
    for entry in entries_in_files(paths):
        message = entry['message'] if entry.get('type') == 'assistant' else {}
        usage = message.get('usage')
        if not usage or message['id'] in seen:
            continue
        seen.add(message['id'])
        cache_write = usage.get('cache_creation_input_tokens') or 0
        cache_write_1h = (usage.get('cache_creation') or {}).get('ephemeral_1h_input_tokens') or 0
        yield datetime.fromisoformat(entry['timestamp']), message['model'], ModelTokens(
            usage['input_tokens'], max(cache_write - cache_write_1h, 0), cache_write_1h,
            usage.get('cache_read_input_tokens') or 0, usage['output_tokens'])


def read_codex_usage(paths):
    """(time, model, ModelTokens) of each call."""
    model = 'unknown'
    for entry in entries_in_files(paths):
        payload = entry.get('payload') or {}
        if entry.get('type') == 'turn_context':
            model = payload['model']
        usage = (payload.get('info') or {}).get('last_token_usage') if payload.get('type') == 'token_count' else None
        if not usage:
            continue
        cached = usage.get('cached_input_tokens') or 0
        cache_write = usage.get('cache_write_input_tokens') or 0
        yield datetime.fromisoformat(entry['timestamp']), model, ModelTokens(
            usage['input_tokens'] - cached - cache_write, cache_write, 0, cached, usage['output_tokens'])


def entries_in_files(paths):
    for path in paths:
        with open(path, 'rb') as fh:
            yield from entries_of(fh)
