"""Starts a draft of the Analyst that a person has approved: it gets the status Todo and the conductor as its only
assignee, with the conductor's key. Library only; receiver.py calls start() for a signed request.

No program can check the approval. A chat with the Analyst is private in Paca, so for the way `chat` there is only the
Analyst's word, and the comment on the Story says so. Whoever can sign a request can start any draft that passes the
points below. What is approved is the draft as it stands when it is read here: the write is bound to that version, and
is not tried again when the draft was changed since. start() answers with one of these:

  {"result": "started"}                         a comment on the Story says which way was used
  {"result": "started", "record": "missing"}    that comment failed, or was not there in time
  {"result": "refused", "point": NAME}          nothing was changed
  {"result": "unknown"}                         the write may have been done, or may still be: look at the Story

and with `http`, Paca's status (0: no answer), when that is the reason. The points, in the order of the checks:

  project                 the project has no task with this key
  analyst                 paca.accounts.analyst is empty, or not the account of an agent in the project
  type, status, assignee  it is no Story, not in Refinement, or somebody has it
  reporter                its reporter is not the Analyst
  form                    its description has not the form that bin/story_check.py checks
  version, changed        Paca gave no version to bind the write to; it was changed after it was read
  paca                    Paca could not be read, or refused the write
  time                    the time ran out before the write
"""
import json
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
from paca_api import Paca, PacaError  # noqa: E402
from story_check import check  # noqa: E402

# way -> the comment on the Story
RECORDS = {'chat': 'Started after a chat with the Analyst. The Analyst reported that a person approved this draft '
                   'there. No program checked that approval, because the chat is private.'}
ITEMS = ('bulletListItem', 'numberedListItem', 'checkListItem', 'toggleListItem')
ONE = threading.Lock()      # one start at a time


def start(cfg, key, way, seconds, log):
    """The answer for the draft `key`, after `seconds` at the latest. A timeout of a request to Paca holds for each wait
    and not for all of it, so the work has a thread of its own, and this one waits for it."""
    work = Start(cfg, key, way)
    threading.Thread(target=work.run, args=(log,), daemon=True).start()
    work.done.wait(seconds)
    with work.turn:
        work.over = True
        return work.answer


class Start:
    """`answer` is at every moment what can be said then, so it also holds when the time runs out."""

    def __init__(self, cfg, key, way):
        self.cfg, self.key, self.way = cfg, key, way
        self.answer, self.over = refused('time'), False
        self.turn, self.done = threading.Lock(), threading.Event()

    def run(self, log):
        try:
            with ONE:
                self.answer = self.steps()
        finally:
            log(f'start of {self.key} by {self.way}: {json.dumps(self.answer)}')    # also when nobody waits any more
            self.done.set()

    def steps(self):
        conf = self.cfg['paca']
        if self.key.rpartition('-')[0] != conf['task_prefix']:
            return refused('project')
        try:
            paca = Paca(self.cfg)
            draft = paca.task(self.key)
            point = wrong(conf, draft, paca.members())
        except PacaError as exc:
            return refused('project' if exc.status == 404 and 'TASK_NOT_FOUND' in str(exc) else 'paca', exc.status)
        if point:
            return refused(point)
        with self.turn:
            if self.over:
                return refused('time')
            self.answer = {'result': 'unknown'}
        try:
            paca.set_status_and_assignees(draft['id'], conf['statuses']['todo'], [conf['members']['conductor']],
                                          conf['statuses']['refinement'], [], draft['version'])
        except PacaError as exc:
            if exc.outcome == 'unknown':
                return {'result': 'unknown', 'http': exc.status}
            return refused('changed' if exc.outcome == 'conflict' else 'paca', exc.status)
        self.answer = {'result': 'started', 'record': 'missing'}
        try:
            paca.add_comment(draft['id'], RECORDS[self.way])
        except PacaError as exc:
            return dict(self.answer, http=exc.status)
        return {'result': 'started'}


def refused(point, http=None):
    return {'result': 'refused', 'point': point, **({} if http is None else {'http': http})}


def wrong(conf, draft, members):
    """The first point in which this is no draft that may be started, or None."""
    analyst = [m['id'] for m in members if m['kind'] == 'agent' and m['account'] == conf['accounts']['analyst']]
    points = (('analyst', not analyst),
              ('type', draft['type'] != conf['types']['story']),
              ('status', draft['status'] != conf['statuses']['refinement']),
              ('assignee', draft['assignees']),
              ('reporter', draft['reporter'] not in analyst),
              ('form', not fits(draft['description'])),
              ('version', draft['version'] is None))
    return next((name for name, failed in points if failed), None)


def fits(description):
    """Has the description the form of a Story? What story_check says of it quotes the draft and goes nowhere."""
    try:
        return not check('\n'.join(lines(description)))[2]
    except (AttributeError, KeyError, TypeError):
        return False        # not the blocks that Paca's own editor and tools write


def lines(blocks, indent=''):
    """BlockNote blocks as the lines of Markdown that story_check tells apart, as Paca's MCP server shows them to the
    conductor. A backslash before a text keeps it from being read as a heading, a point or a code block."""
    for block in blocks or []:
        kind, text, item = block['type'], words(block.get('content')), block['type'] in ITEMS
        if kind == 'heading':
            shown = ['#' * block['props']['level'] + ' ' + text]
        elif kind in ('codeBlock', 'mermaid'):
            shown = ['```', '```']
        else:       # a block without words, such as an image, is there all the same
            text = text or ('' if item or kind == 'paragraph' else kind)
            shown = ['- ' * item + '\\' * bool(text) + text]
        yield from ['', *(indent + line for line in shown)]
        yield from lines(block.get('children'), indent + '  ' * item)


def words(content):
    """The text of a block in one line. A star stands for a style or a link: such a heading is not the plain one. The
    content of a table is no list, and has no words here."""
    text = ''
    for x in content if isinstance(content, list) else []:
        if x['type'] == 'text':
            text += ('*' if x.get('styles') else '') + x['text']
        else:
            text += '*' + (words(x.get('content')) or x['type'])
    return ' '.join(text.split())
