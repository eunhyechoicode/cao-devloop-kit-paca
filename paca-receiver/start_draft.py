"""Starts a draft of the Analyst that a person has approved: it gets the status Todo and the conductor as its only
assignee, with the conductor's key. Library only; request_handler.py calls start() for a signed request.

A request to start a draft goes to the webhook's path with /start behind it. That path exists only when
paca_receiver.start_secret_file names a file (mode 0600) with a secret that is neither the webhook's nor the
conductor's key. It is a POST of just {"key": "DEV-8", "sent_at": "2026-12-25T10:11:12Z"} with the header
X-Devloop-Signature: sha256=<the HMAC-SHA256 of the raw body in hex>; sent_at is UTC, with or without decimals, and at
most max_age_seconds from now, either way. The request itself does the work, not the board reader, which can
be busy for minutes. The answer is 200 with the JSON of start(), or 409 when this very request was accepted before
(starts.json holds it until its time has run out). With any other status it has started nothing.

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
import hashlib
import json
import os
import re
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
from paca_api import Paca, PacaError, read_private  # noqa: E402
from signed_request import check_signed_body, is_recent, read_secret  # noqa: E402
from story_check import check  # noqa: E402

# way -> the comment on the Story
RECORDS = {'chat': 'Started after a chat with the Analyst. The Analyst reported that a person approved this draft '
                   'there. No program checked that approval, because the chat is private.'}
ITEMS = ('bulletListItem', 'numberedListItem', 'checkListItem', 'toggleListItem')
ONE = threading.Lock()      # one start at a time
STARTS_LOCK = threading.Lock()   # for starts.json


def start_path(receiver):
    return receiver['path'].rstrip('/') + '/start'


def check_start_request(cfg, store, secret, headers, read):
    """(status, reason, the draft's key or None) for one POST to start_path(). With a key it is accepted, just once."""
    receiver = cfg['paca_receiver']
    status, reason, raw = check_signed_body(receiver, secret, 'X-Devloop-Signature', headers, read)
    if status:
        return status, reason, None
    try:
        body = json.loads(raw)
        if set(body) != {'key', 'sent_at'} or not re.fullmatch(r'[A-Z0-9]{1,10}-[1-9][0-9]{0,8}', body['key']):
            raise ValueError
    except (TypeError, ValueError):
        return 400, 'signed, but not just a key and a time', None
    seconds = receiver['max_age_seconds']
    if not is_recent(body['sent_at'], seconds, seconds):
        return 400, 'sent_at is no time, or further than max_age_seconds from now', None
    digest = hashlib.sha256(raw).hexdigest()
    with STARTS_LOCK:
        try:
            with open(store.path('starts.json')) as fh:
                seen = json.load(fh)
        except FileNotFoundError:
            seen = {}
        except (OSError, ValueError) as exc:    # not empty: a request in it would be accepted again
            return 503, f"the request for {body['key']}: starts.json cannot be read: {type(exc).__name__}", None
        if digest in seen:
            return 409, f"this request for {body['key']} was accepted before", None
        seen = {old: at for old, at in seen.items() if is_recent(at, seconds, seconds)}
        try:
            store.write('starts.json', dict(seen, **{digest: body['sent_at']}))
        except OSError as exc:      # it could come again, so it is not accepted
            return 503, f"the request for {body['key']} cannot be kept: {exc.strerror}", None
    return 200, 'accepted', body['key']


def read_start_secret(cfg):
    """None without the setting: then there is no path to start a draft."""
    receiver = cfg['paca_receiver']
    if not receiver.get('start_secret_file'):
        return None
    secret = read_secret(receiver, 'start_secret_file')
    if secret in (read_secret(receiver), read_private(cfg['paca']['key_file'])):
        raise PacaError(0, "paca_receiver.start_secret_file needs a secret of its own, not the webhook's and not the "
                           "conductor's key")
    return secret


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
