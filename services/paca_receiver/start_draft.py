"""Starts a draft of the Analyst that a person has approved: it gets the status Todo and the conductor as its only
assignee, with the conductor's key. Library only; request_handler.py calls start() for a signed request, and
start_by_comment.py uses Start for a person's comment on the draft.

A request to start a draft goes to the webhook's path with /start behind it. That path exists only when
paca_receiver.start_secret_file names a file (mode 0600) with a secret that is neither the webhook's nor the
conductor's key. It is a POST of just {"key": "DEV-8", "sent_at": "2026-12-25T10:11:12Z"} with the header
X-Devloop-Signature: sha256=<the HMAC-SHA256 of the raw body in hex>; sent_at is UTC, with or without decimals, and at
most max_age_seconds from now, either way. The request itself does the work, not the board reader, which can
be busy for minutes. The answer is 200 with the JSON of start(), or 409 when this very request was accepted before
(starts.json holds it until its time has run out). With any other status it has started nothing.

For the way `chat` no program can check the approval. A chat with the Analyst is private in Paca, so there is only the
Analyst's word, and the comment on the Story says so. Whoever can sign a request can start any draft that passes the
points below. For the way `comment` Paca names the author, so start_by_comment.py checks the approval, and the comment
on the Story names that comment and its author. That way has the draft's id instead of its key, and waits for the end:
its answer is never `time`.

What is approved is the draft as it stands when it is read here: the write is bound to that version, and is not tried
again when the draft was changed since. The answer is one of these:

  {"result": "started"}                         a comment on the Story says which way was used
  {"result": "started", "record": "missing"}    that comment failed, or was not there in time
  {"result": "refused", "point": NAME}          nothing was changed
  {"result": "unknown"}                         the write may have been done, or may still be: look at the Story

and with `http`, Paca's status (0: no answer), when that is the reason. The points, in the order of the checks:

  project                 the project has no task with this key or id
  analyst                 paca.accounts.analyst is empty, or not the account of an agent in the project
  type, status, assignee  it is no Story, not in Refinement, or somebody has it
  reporter                its reporter is not the Analyst
  form                    its description has not the form that commands/story_check.py checks
  version, changed        Paca gave no version to bind the write to; it was changed after it was read
  paca                    Paca could not be read, or refused the write
  time                    the time ran out before the write
"""
import hashlib
import json
import re
import threading
from enum import StrEnum

from shared.paca.api import Paca, PacaError, WriteOutcome
from shared.paca.statuses import BoardStatus
from shared.settings import UUID
from shared.story.story_format import read_goal_criteria_and_errors
from shared.team.roles import TeamRole
from shared.private_file import read_private
from services.paca_receiver.signed_request import check_signed_body, is_recent, read_secret


class StartWay(StrEnum):
    """How a person approves the start of a draft."""
    CHAT = 'chat'           # in a chat with the Analyst, whose tool sends the signed request
    COMMENT = 'comment'     # by a comment on the draft


# The end of the comment on the Story, for each way.
WAITS_FOR_ITS_TURN = ('The Story is in Todo and waits for its turn. The team begins when no other Story is open and '
                      'its sessions are cleared, which takes some minutes.')
# way -> the comment on the Story, for a way that has the same one for each start
APPROVAL_COMMENTS = {
    StartWay.CHAT: 'Started after a chat with the Analyst. The Analyst reported that a person approved this draft '
                   f'there. No program checked that approval, because the chat is private. {WAITS_FOR_ITS_TURN}'}
LIST_ITEM_TYPES = ('bulletListItem', 'numberedListItem', 'checkListItem', 'toggleListItem')
ONE_AT_A_TIME = threading.Lock()     # for the starts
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
                accepted_before = json.load(fh)
        except FileNotFoundError:
            accepted_before = {}
        except (OSError, ValueError) as exc:    # not empty: a request in it would be accepted again
            return 503, f"the request for {body['key']}: starts.json cannot be read: {type(exc).__name__}", None
        if digest in accepted_before:
            return 409, f"this request for {body['key']} was accepted before", None
        accepted_before = {old: at for old, at in accepted_before.items() if is_recent(at, seconds, seconds)}
        try:
            store.write('starts.json', dict(accepted_before, **{digest: body['sent_at']}))
        except OSError as exc:      # it could come again, so it is not accepted
            return 503, f"the request for {body['key']} cannot be kept: {exc.strerror}", None
    return 200, 'accepted', body['key']


def read_start_secret(cfg):
    """None without the setting: then there is no path to start a draft."""
    receiver = cfg['paca_receiver']
    if not receiver.get('start_secret_file'):
        return None
    secret = read_secret(receiver, 'start_secret_file')
    try:
        others = read_secret(receiver), read_private(cfg['paca']['key_file'])
    except OSError as exc:
        raise PacaError(0, exc) from None
    if secret in others:
        raise PacaError(0, "paca_receiver.start_secret_file needs a secret of its own, not the webhook's and not the "
                           "conductor's key")
    return secret


def start(cfg, key, way, seconds, log):
    """The answer for the draft `key`, after `seconds` at the latest. A timeout of a request to Paca holds for each wait
    and not for all of it, so the work has a thread of its own, and this one waits for it."""
    work = Start(cfg, key, way, APPROVAL_COMMENTS[way])
    threading.Thread(target=work.run, args=(log,), daemon=True).start()
    work.done.wait(seconds)
    with work.answer_lock:
        work.time_is_up = True
        return work.answer


class Start:
    """`answer` is at every moment what can be said then, so it also holds when the time runs out. `ref` is the draft's
    key or its id, and `approval_comment` the text of the comment on the Story."""

    def __init__(self, cfg, ref, way, approval_comment):
        self.cfg, self.ref, self.way, self.approval_comment = cfg, ref, way, approval_comment
        self.answer, self.time_is_up = refused('time'), False
        self.answer_lock, self.done = threading.Lock(), threading.Event()

    def run(self, log):
        try:
            with ONE_AT_A_TIME:
                self.answer = self.check_and_start()
        finally:
            log(f'start of {self.ref} by {self.way}: {json.dumps(self.answer)}')    # also when nobody waits any more
            self.done.set()

    def check_and_start(self):
        conf = self.cfg['paca']
        if not re.fullmatch(UUID, self.ref) and self.ref.rpartition('-')[0] != conf['task_prefix']:
            return refused('project')
        try:
            paca = Paca(self.cfg)
            draft = paca.task(self.ref)
            point = first_wrong_point(conf, draft, paca.members())
        except PacaError as exc:
            return refused('project' if exc.status == 404 and 'TASK_NOT_FOUND' in str(exc) else 'paca', exc.status)
        if point:
            return refused(point)
        with self.answer_lock:
            if self.time_is_up:
                return refused('time')
            self.answer = {'result': 'unknown'}
        try:
            paca.set_status_and_assignees(draft['id'],
                                          conf['statuses'][BoardStatus.TODO], [conf['members'][TeamRole.CONDUCTOR]],
                                          conf['statuses'][BoardStatus.REFINEMENT], [], draft['version'])
        except PacaError as exc:
            if exc.outcome == WriteOutcome.UNKNOWN:
                return {'result': 'unknown', 'http': exc.status}
            return refused('changed' if exc.outcome == WriteOutcome.CONFLICT else 'paca', exc.status)
        self.answer = {'result': 'started', 'record': 'missing'}
        try:
            paca.add_comment(draft['id'], self.approval_comment)
        except PacaError as exc:
            return dict(self.answer, http=exc.status)
        return {'result': 'started'}


def refused(point, http=None):
    return {'result': 'refused', 'point': point, **({} if http is None else {'http': http})}


def first_wrong_point(conf, draft, members):
    """The first point in which this is no draft that may be started, or None."""
    analyst_ids = [m['id'] for m in members if m['kind'] == 'agent' and m['account'] == conf['accounts']['analyst']]
    points = (('analyst', not analyst_ids),
              ('type', draft['type'] != conf['types']['story']),
              ('status', draft['status'] != conf['statuses'][BoardStatus.REFINEMENT]),
              ('assignee', draft['assignees']),
              ('reporter', draft['reporter'] not in analyst_ids),
              ('form', not has_story_format(draft['description'])),
              ('version', draft['version'] is None))
    return next((name for name, failed in points if failed), None)


def has_story_format(description):
    """Has the description the form of a Story? What story_format.py says of it quotes the draft and goes nowhere."""
    try:
        return not read_goal_criteria_and_errors('\n'.join(markdown_lines(description)))[2]
    except (AttributeError, KeyError, TypeError):
        return False        # not the blocks that Paca's own editor and tools write


def markdown_lines(blocks, indent=''):
    """BlockNote blocks as the lines of Markdown that story_format.py tells apart, as Paca's MCP server shows them to
    the conductor. A backslash before a text keeps it from being read as a heading, a point or a code block."""
    for block in blocks or []:
        kind, text, is_list_item = block['type'], block_text(block.get('content')), block['type'] in LIST_ITEM_TYPES
        if kind == 'heading':
            shown = ['#' * block['props']['level'] + ' ' + text]
        elif kind in ('codeBlock', 'mermaid'):
            shown = ['```', '```']
        else:       # a block without words, such as an image, is there all the same
            text = text or ('' if is_list_item or kind == 'paragraph' else kind)
            shown = ['- ' * is_list_item + '\\' * bool(text) + text]
        yield from ['', *(indent + line for line in shown)]
        yield from markdown_lines(block.get('children'), indent + '  ' * is_list_item)


def block_text(content):
    """The text of a block in one line. A star stands for a style or a link: such a heading is not the plain one. The
    content of a table is no list, and has no words here."""
    text = ''
    for x in content if isinstance(content, list) else []:
        if x['type'] == 'text':
            text += ('*' if x.get('styles') else '') + x['text']
        else:
            text += '*' + (block_text(x.get('content')) or x['type'])
    return ' '.join(text.split())
