"""The files in which Claude Code and Codex keep their conversations: which session began in a working folder, and when
it was written to. Nothing here changes one. Library only.

Their form belongs to the two programs. This was seen in Claude Code 2.1 and Codex 0.180, a line of JSON for each entry:

  Claude Code   <the working folder, with - for each / and space>/<session id>.jsonl. The first lines have no time and
                no `cwd`. The conversations of its subagents are in a folder below that one.
  Codex         <year>/<month>/<day>/rollout-<time>-<session id>.jsonl. The first line, `session_meta`, has the `cwd`
                and when the session began. The file is written with the first message, which can be much later.
"""
import fnmatch
import glob
import json
import os
import re
from collections import namedtuple
from datetime import datetime
from pathlib import Path

from shared.team.roles import Provider

Conversation = namedtuple('Conversation', 'session_id began last_written')


def read_conversations(cfg, provider, workdir):
    """A Conversation for each session of this provider that began in this working folder."""
    read_file = read_codex_file if provider == Provider.CODEX else read_claude_code_file
    found = [read_file(path, os.path.realpath(workdir)) for path in find_conversation_files(cfg, provider, workdir)]
    return [conversation for conversation in found if conversation]


def raise_for_unreadable_line(cfg, provider, workdir):
    """For when no conversation fits. read_conversations() passes over a line that it cannot read, and that line may be
    the one that says where a session began or that it was written to. It is an error here, but not when it is only half
    written yet, or stands in a Codex file whose first line says that the session is not of this folder."""
    for path in find_conversation_files(cfg, provider, workdir):
        with open(path, 'rb') as fh:
            entries = (json.loads(line) for line in fh if line.endswith(b'\n'))
            if provider == Provider.CODEX and not begins_codex_session(next(entries, {}), os.path.realpath(workdir)):
                continue
            for _ in entries:       # each line is read on its way
                pass


def find_conversation_files(cfg, provider, workdir):
    """Those that may have a session of this working folder. What is in the file decides."""
    folder = cfg['conversation_folders'][provider]
    if provider == Provider.CODEX:
        return find_files(folder, '*', '*', '*', 'rollout-*.jsonl')
    name = re.sub('[^A-Za-z0-9]', '?', os.path.realpath(workdir))       # `?` for all that may have become a `-`
    return find_files(folder, name, '*.jsonl')


def find_files(folder, pattern, *deeper_patterns):
    """What glob.glob() finds below this folder with a pattern for each level. But a folder that is there and cannot be
    listed is an error, where glob goes on as if it were empty."""
    try:
        names = os.listdir(folder)
    except (FileNotFoundError, NotADirectoryError):
        return []
    paths = [os.path.join(folder, name) for name in fnmatch.filter(names, pattern) if not name.startswith('.')]
    return [found for path in paths for found in find_files(path, *deeper_patterns)] if deeper_patterns else paths


def find_files_at_any_depth(folder, pattern):
    """As find_files(), in this folder and in all folders below it."""
    return find_files(folder, pattern) + [found for path in find_files(folder, '*')
                                          for found in find_files_at_any_depth(path, pattern)]


def files_of_session(cfg, provider, session_id):
    """The paths of the files of this session, with those of its subagents, which come first. Empty when its own file is
    not there. A folder of its subagents that cannot be listed is an error, as their files would be missing."""
    folder, name = glob.escape(cfg['conversation_folders'][provider]), glob.escape(session_id)
    if provider == Provider.CODEX:
        return glob.glob(f'{folder}/*/*/*/rollout-*-{name}.jsonl')
    own = glob.glob(f'{folder}/*/{name}.jsonl')
    of_subagents = [found for path in glob.glob(f'{folder}/*/{name}')
                    for found in find_files_at_any_depth(path, '*.jsonl')] if own else []
    return sorted(own + of_subagents, key=Path)


def read_claude_code_file(path, workdir):
    """Its Conversation, or None when the session began in another folder."""
    with open(path, 'rb') as fh:
        lines = fh.readlines()
    began_in = next((entry['cwd'] for entry in entries_of(lines) if entry.get('cwd')), None)
    if began_in != workdir:
        return None
    return Conversation(Path(path).stem, first_time(lines), first_time(reversed(lines)))


def read_codex_file(path, workdir):
    """Its Conversation, or None when the session began in another folder, or in a Codex that wrote another form."""
    with open(path, 'rb') as fh:
        lines = [fh.readline()]
        first = next(entries_of(lines), {})
        if not begins_codex_session(first, workdir):
            return None
        lines += fh.readlines()
    session = first['payload']
    if not isinstance(session['id'], str) or not session['id']:
        raise ValueError('the session id is no text')
    return Conversation(session['id'], datetime.fromisoformat(session['timestamp']), first_time(reversed(lines)))


def begins_codex_session(first_entry, workdir):
    return first_entry.get('type') == 'session_meta' and first_entry['payload'].get('cwd') == workdir


def entries_of(lines):
    """The entries in these lines, without a line that is only half written yet."""
    for line in lines:
        try:
            yield json.loads(line)
        except ValueError:
            continue


def first_time(lines):
    """The time of the first of these lines that has one."""
    return next(datetime.fromisoformat(entry['timestamp']) for entry in entries_of(lines) if entry.get('timestamp'))
