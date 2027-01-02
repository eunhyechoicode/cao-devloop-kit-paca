"""Starts a draft of the Analyst because a person commented on it that it should be started. Library only;
start_by_comment() is called with the ids of a board event task.comment.added.

The comment is read from Paca, which writes the author of each comment itself. So here a check holds the approval: the
author is a member of the kind human, and the whole comment is one of WORDINGS, the fixed texts that start a draft.
Anything else starts nothing and gets no answer. Nor does such a comment on a task that is no draft, where it may be the
answer to a question of the conductor: only the log says why nothing was done. start_draft.py checks the draft and
starts it. How that ended goes back to comment_reader.py, which has the board read and a person told.

One comment is handled once. Its id is in handled_comments.json before the task is read and before anything is written
to Paca, so nothing more is done for it after a stop in between, nor when the task was no draft or could not be read.
The ids are never dropped, unlike those of starts.json: a comment has no time after which it is refused, and it would
start the draft again after a move back to Refinement.

Read in the source of the supported Paca release, not tried: the editor and Paca's MCP server write a comment as
BlockNote blocks, the editor without empty blocks at the end. A mention is an inline item of the type teamMention, also
when somebody typed @ and the name of a user: Paca turns that into one when the project has the member. Any other @name
stays text, and is no mention here either. A comment that was sent as {"text": ...} stays as it is.
"""
import json
import threading
from collections import namedtuple

from shared.paca.api import MemberType, Paca, PacaError
from shared.paca.statuses import BoardStatus
from shared.team.roles import TeamRole
from services.paca_receiver.receiver_log import write_log
from services.paca_receiver.start_draft import WAITS_FOR_ITS_TURN, Start, StartWay, refused

WORDINGS = ('start', 'start it', 'start this', 'start this draft', 'start this story', '/start',
            '시작', '시작해', '시작해줘', '시작해 주세요', '진행해', '진행해줘', '진행해 주세요')
END_PUNCTUATION = '.!…。！'      # no question mark: a question starts nothing
APPROVAL_COMMENT = ('Started by the comment {comment_id} on this Story, written by the member {author}. The receiver '
                    'read it from Paca: its author is a person, and the whole comment is a wording that starts a '
                    f'draft. {WAITS_FOR_ITS_TURN}')
HANDLED_COMMENTS_LOCK = threading.Lock()     # for handled_comments.json

# How the start that a comment asked for ended. `task_name` is the task's key, or its id when the task could not be
# read; `answer` is one of those that start_draft.py lists.
EndedStart = namedtuple('EndedStart', 'task_id task_name answer')


def start_by_comment(cfg, store, task_id, comment_id):
    """Starts the draft when this comment on it says so, and comes back when that has ended, however long it takes.
    Returns the EndedStart, or None for a comment that gets no answer."""
    if not cfg['paca']['accounts']['analyst'] or not task_id or not comment_id:
        return
    try:
        paca = Paca(cfg)
        comment = next((c for c in paca.comments(task_id) if c['id'] == comment_id), None)
        if not comment or not is_person(comment['author'], paca.members()) or not is_wording(comment['content']):
            return
    except PacaError as exc:
        return write_log(store, f'the comment {comment_id} was not read, so it starts nothing: {exc}')
    if not note_as_handled(store, comment_id):
        return
    try:
        task = paca.task(task_id)
    except PacaError as exc:
        error = ' '.join(str(exc).split())      # in one line, also when Paca's answer has several
        write_log(store, f'the task {task_id} was not read, so the comment {comment_id} starts nothing: {error}')
        return EndedStart(task_id, task_id, refused('paca', exc.status))
    if reason := why_no_draft(cfg['paca'], task):
        return write_log(store, f"the comment {comment_id} starts nothing: {task['key']} is no draft, {reason}")
    work = Start(cfg, task_id, StartWay.COMMENT,
                 APPROVAL_COMMENT.format(comment_id=comment_id, author=comment['author']))
    work.run(lambda line: write_log(store, line))
    return EndedStart(task_id, task['key'], work.answer)


def why_no_draft(conf, task):
    """The reason why this task is no draft, or None when it is one. A Story in Refinement that the conductor has is
    none: a person stopped it, or the conductor gave it up."""
    if task['type'] != conf['types']['story']:
        return f"its type is {task['type']!r}"
    if task['status'] != conf['statuses'][BoardStatus.REFINEMENT]:
        return f"its status is {task['status']!r}"
    if conf['members'][TeamRole.CONDUCTOR] in task['assignees']:
        return 'the conductor is among its assignees'
    return None


def is_person(member_id, members):
    return any(m['id'] == member_id and m['kind'] == MemberType.HUMAN for m in members)


def is_wording(content):
    """Is the whole comment one of WORDINGS, but for a leading mention and END_PUNCTUATION?"""
    text = text_after_mention(content)
    return text is not None and to_compare(text).rstrip(END_PUNCTUATION) in map(to_compare, WORDINGS)


def to_compare(text):
    """Without spaces and capitals, which do not matter."""
    return ''.join(text.split()).lower()


def text_after_mention(content):
    """The text of a comment without one leading mention. None when anything in it is no plain text in one paragraph: a
    list, a quote, a style or a link says more than its words."""
    if isinstance(content, dict):
        return content['text'] if set(content) == {'text'} else None
    if len(content) != 1 or content[0]['type'] != 'paragraph' or content[0].get('children'):
        return None
    items = [item for item in content[0]['content'] if not is_plain_text(item) or item['text'].strip()]
    if items and items[0]['type'] == 'teamMention':
        items = items[1:]
    return ''.join(item['text'] for item in items) if all(map(is_plain_text, items)) else None


def is_plain_text(item):
    return item['type'] == 'text' and not item.get('styles')


def note_as_handled(store, comment_id):
    """False when it was handled before, or when that cannot be read or kept: then it must start nothing."""
    with HANDLED_COMMENTS_LOCK:
        try:
            with open(store.path('handled_comments.json')) as fh:
                handled = json.load(fh)
        except FileNotFoundError:
            handled = []
        except (OSError, ValueError) as exc:    # not empty: a comment in it would start its draft again
            write_log(store, f'the comment {comment_id} starts nothing: handled_comments.json cannot be read: '
                             f'{type(exc).__name__}')
            return False
        if comment_id in handled:
            write_log(store, f'the comment {comment_id} was handled before')
            return False
        try:
            store.write('handled_comments.json', [*handled, comment_id])
        except OSError as exc:
            write_log(store, f'the comment {comment_id} starts nothing, because it cannot be kept: {exc.strerror}')
            return False
    return True
