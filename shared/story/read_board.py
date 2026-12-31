"""Reads a Story and its subtasks from the Paca board as they are now, for commands/story.py, commands/gate/facts.py and
devloop-paca-receiver. Nothing is written here, neither to the board nor to a file; shared/story/write_board.py writes
to the board. Two functions change the record that they are given, and leave the writing of it to their caller:
read_before_write() and its step accept_on_story(). Library only.

What the record knows of one task on the board is its `board`: `seen` is the status and the assignees as the team left
them, `sent` is a write whose outcome is not known yet.
"""
from shared.paca.api import Paca, PacaError, WriteOutcome
from shared.paca.statuses import BoardStatus
from shared.story.compare_subtasks import on_board, relevant
from shared.story.status import StoryEnd
from shared.story.stops import has_unposted_question, is_being_given_up, open_question
from shared.story.story_on_board import status_name, stopped_on_board
from shared.team.roles import TeamRole


def names_of(paca, ids):
    try:
        names = {m['id']: f"{m['name']} ({m['id']})" for m in paca.members()}
    except PacaError:
        names = {}      # what was found counts without the names too
    return ', '.join(names.get(i, i) for i in ids) or 'nobody'


class StoryLost(Exception):
    """The Story is no longer the team's: `how` it was lost, and what was `found`."""

    def __init__(self, how, found):
        super().__init__(found)
        self.how, self.found = how, found


class StoryStopped(StoryLost):
    """It is the team's still, but a person stopped it on the board, and the record does not know yet."""


class TaskChanged(PacaError):
    """A person changed a task that the team was to write. `found` is how it is now, None when it is no work item of
    the Story any more."""

    def __init__(self, why, found):
        super().__init__(0, why, WriteOutcome.CONFLICT)
        self.found = found


def read_story(cfg, data, paca):
    """The Story as Paca has it now, for every read of it after `open`. Raises StoryLost when a person took
    the conductor off it, or when Paca does not have it any more. Any other 404 says nothing about the Story.
    Raises StoryStopped when it is in Refinement and neither the team's giving up nor a known stop explains that.
    The rule kept here: a Story that a person took over or deleted ends where it is read."""
    try:
        story = paca.task(data['story'])
    except PacaError as exc:
        if exc.status == 404 and 'TASK_NOT_FOUND' in str(exc):
            raise StoryLost(StoryEnd.DELETED, 'Paca has no such task any more') from None
        raise
    if cfg['paca']['members'][TeamRole.CONDUCTOR] not in story['assignees']:
        raise StoryLost(StoryEnd.TAKEN_OVER,
                        f"it is assigned to {names_of(paca, story['assignees'])}, no longer to the conductor")
    refinement = status_name(cfg, BoardStatus.REFINEMENT)
    if story['status'] == refinement and data['board_status'] != BoardStatus.REFINEMENT \
            and not stopped_on_board(data):
        raise StoryStopped(BoardStatus.REFINEMENT,
                           f'a person set it to {refinement!r} on the board; it goes on when a person '
                           f"sets it to {data['board']['seen']['status']!r} again")
    return story


def is_set_back(cfg, data, story):
    """Has the person who stopped the Story set its status back: to the one the team left, or the one it is due?"""
    return stopped_on_board(data) and story['status'] in (data['board']['seen']['status'],
                                                          status_name(cfg, data['board_status']))


def why_no_work_item(cfg, data, task):
    """Why a subtask is no work item of the Story any more, or None."""
    if task['parent'] != data['story_id']:
        return f"it is no longer a subtask of {data['story']}"
    if not relevant(cfg, [task]):
        return f"its type is {task['type'] or 'none'} now, so it is no work item"
    return None


def accept_on_story(cfg, data, board, fields, found):
    """Take over what a person may do on the Story: bring its assignees to what is due, and leave it to the conductor
    alone, as long as that can be no answer to the question: it is not posted, or the team did not try yet to add the
    person who is asked. When the team gives the Story up, it may also be in Refinement already. Changes `seen` in the
    record. Returns the write that is `sent` still, or None when there is none or this settled it."""
    question, seen, sent = open_question(data), board['seen'], board.get('sent')
    conductor_alone = found['assignees'] == [cfg['paca']['members'][TeamRole.CONDUCTOR]]
    can_be_no_answer = question and (has_unposted_question(data)
                                     or not sent and question['person'] not in seen['assignees'])
    settled = []
    if found['assignees'] == fields.get('assignees') or conductor_alone and can_be_no_answer:
        settled.append('assignees')
    if is_being_given_up(data) and found['status'] == fields['status']:
        settled.append('status')
    seen.update({field: found[field] for field in settled})
    return None if sent and sent['field'] in settled else sent


def was_done(sent, left, found):
    """Is the task as the write without an answer leaves it? The rule kept here: a write whose answer was lost is not
    made twice."""
    return bool(sent) and found == dict(left, **{sent['field']: sent['value']})


def why_not_as_left(paca, seen, left, sent, task):
    """What a person changed on the task since the team left it, or None. As it was left, but with another version than
    the one of the write without an answer, that write may have been taken back: a change, like anything else. Changes
    that cancel out are none."""
    found = on_board(task)
    if found != left:
        return (f"it has status {found['status']!r}, assigned to {names_of(paca, found['assignees'])}; the team "
                f"left it with status {seen['status']!r}, assigned to {names_of(paca, seen['assignees'])}")
    if not sent or sent['version'] == task['version']:
        return None
    right = (f"status to {sent['value']!r}" if sent['field'] == 'status' else
             f"assignee to {names_of(paca, sent['value'])} alone")
    return f'the last write to it has no answer, and the task was changed since; set its {right} to go on'


def read_before_write(cfg, data, paca, key, board, fields, field):
    """Read a task before a write to it, and return it: that write is then bound to its version. The rule kept here: a
    person's change is never overwritten. Raises TaskChanged unless the task is as the team left it, or as the one write
    whose answer is missing (`sent`) leaves it. Before a write to a subtask the Story is read too, because it has to be
    the team's still. The Story's status only has to be as the team left it for a write of the status. `fields` is what
    is due for the task, {field: value}, and `field` the one to write.
    Changes the record: `seen` takes over what is settled, and `sent` goes."""
    story = read_story(cfg, data, paca)
    if key == data['story']:
        task, sent = story, accept_on_story(cfg, data, board, fields, on_board(story))
        left = board['seen'] if field == 'status' else dict(board['seen'], status=story['status'])
    else:
        task, sent, left = paca.task(key), board.get('sent'), board['seen']
        if why := why_no_work_item(cfg, data, task):
            raise TaskChanged(why, None)
    if was_done(sent, left, on_board(task)):
        board['seen'][sent['field']] = sent['value']
    elif why := why_not_as_left(paca, board['seen'], left, sent, task):
        raise TaskChanged(why, on_board(task))
    board.pop('sent', None)
    return task


def find_posted_comment(wanted, comments):
    """The id of the `wanted` comment, a question or the reason of a stop, or None when it is not posted. After a lost
    answer it is the comment with its text that was not there `before` the first try. The rule kept here: neither is
    posted twice."""
    return wanted['comment'] or next((c['id'] for c in comments if 'before' in wanted and
                                      c['id'] not in wanted['before'] and c['content'] == {'text': wanted['text']}),
                                     None)


def find_answer(cfg, data, paca, comment_id=None):
    """The id of the question's comment, and what answers it on the board, or None: a comment by a human member
    after that one (Paca lists the newest first), or that the asked person, once added, is off the Story. One
    without the conductor is taken over, whatever else was said. For `resume` and the receiver. With the id of a
    comment, `comment_id`, only that one is an answer, and it says whose it is."""
    question, people = open_question(data), [m['id'] for m in paca.members() if m['kind'] == 'human']
    on_story, comments = read_story(cfg, data, paca)['assignees'], paca.comments(data['story'])
    ids, own = [c['id'] for c in comments], find_posted_comment(question, comments)
    if own not in ids:
        return own, None
    for comment in comments[:ids.index(own)]:
        if comment['author'] in people and comment_id in (None, comment['id']):
            whose = f" of {comment['author_name']} ({comment['author']})" if comment_id else ''
            return own, f"comment {comment['id']}{whose}"
    if comment_id:
        return own, None
    added = question['person'] in data['board']['seen']['assignees']
    return own, 'left the Story' if added and question['person'] not in on_story else None


def read_subtasks(paca, story):
    """The Story's direct subtasks, each with the kinds of its assignees."""
    kinds = {m['id']: m['kind'] for m in paca.members()}
    return [dict(x, assignees={a: kinds.get(a) for a in x['assignees']}) for x in paca.subtasks(story['id'])]


def read_subtasks_and_status(cfg, data):
    """(the Story's direct subtasks, as read_subtasks() gives them; its own status)"""
    paca = Paca(cfg)
    story = read_story(cfg, data, paca)
    return read_subtasks(paca, story), story['status']
