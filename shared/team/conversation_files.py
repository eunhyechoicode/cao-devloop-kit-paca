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
    folder, workdir = cfg['conversation_folders'][provider], os.path.realpath(workdir)
    if provider == Provider.CODEX:
        found = [read_codex_file(path, workdir) for path in find_codex_files(cfg)]
    else:       # `?` for all that may have become a `-`; the `cwd` in the file decides
        name = re.sub('[^A-Za-z0-9]', '?', workdir)
        found = [read_claude_code_file(path, workdir) for path in find_files(folder, name, '*.jsonl')]
    return [conversation for conversation in found if conversation]


def raise_for_unreadable_first_line(cfg, provider):
    """For when no conversation fits. read_conversations() passes over a Codex file whose first line cannot be read, as
    nothing else says where its session began: it may be the one that is missing. That is an error here, but not a line
    that is only half written yet."""
    for path in find_codex_files(cfg) if provider == Provider.CODEX else ():
        with open(path, 'rb') as fh:
            first_line = fh.readline()
        if first_line.endswith(b'\n'):
            json.loads(first_line)


def find_codex_files(cfg):
    return find_files(cfg['conversation_folders'][Provider.CODEX], '*', '*', '*', 'rollout-*.jsonl')


def find_files(folder, pattern, *deeper_patterns):
    """What glob.glob() finds below this folder with a pattern for each level. But a folder that is there and cannot be
    listed is an error, where glob goes on as if it were empty."""
    try:
        names = os.listdir(folder)
    except (FileNotFoundError, NotADirectoryError):
        return []
    paths = [os.path.join(folder, name) for name in fnmatch.filter(names, pattern) if not name.startswith('.')]
    return [found for path in paths for found in find_files(path, *deeper_patterns)] if deeper_patterns else paths


def files_of_session(cfg, provider, session_id):
    """The paths of the files of this session, with those of its subagents, which come first. Empty when its own file is
    not there."""
    folder, name = glob.escape(cfg['conversation_folders'][provider]), glob.escape(session_id)
    if provider == Provider.CODEX:
        return glob.glob(f'{folder}/*/*/*/rollout-*-{name}.jsonl')
    own = glob.glob(f'{folder}/*/{name}.jsonl')
    return own and sorted(own + glob.glob(f'{folder}/*/{name}/**/*.jsonl', recursive=True), key=Path)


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
        if first.get('type') != 'session_meta' or first['payload'].get('cwd') != workdir:
            return None
        lines += fh.readlines()
    session = first['payload']
    if not isinstance(session['id'], str) or not session['id']:
        raise ValueError('the session id is no text')
    return Conversation(session['id'], datetime.fromisoformat(session['timestamp']), first_time(reversed(lines)))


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
