"""Writes to the Paca board what is due by the record of a Story: the status and the assignees of the Story and of its
subtasks, the question to a person, and why the Story is stopped. What is there now is read by
shared/story/read_board.py. Library only.

The record is written before each write to the board and after it. So a command that is cut off, or that gets no answer,
leaves in the record what it was doing, and the next one goes on from there.
"""
from collections import namedtuple

from shared.paca.api import Paca, PacaError, WriteOutcome
from shared.paca.statuses import BoardStatus
from shared.settings import board_on
from shared.story.read_board import TaskChanged, find_posted_comment, read_before_write, read_story
from shared.story.record_questions import is_human, taken_by_person
from shared.story.records import now, write_record
from shared.story.status import CLOSED, StopReason, StoryEnd, TaskStatus
from shared.story.stops import (begin_stop, end_without_merge, has_unposted_question, is_being_given_up,
                                open_question, stop_besides_refinement, unposted_reason_comment)
from shared.story.story_on_board import set_board_status, status_name, stopped_on_board
from shared.story.task_status import STATUS_JOB, TASK_TO_BOARD, acting, status_of
from shared.team.roles import TeamRole, agent_name

# What is due for one task: its `key`, its `board` in the record, the `fields` that have to be there, {field: value},
# and the `assignee` in the words of a note, or None.
DueWrite = namedtuple('DueWrite', 'key board fields assignee')


def next_field(board, fields):
    """The field to write next, or None, in the order of `fields`."""
    return next((field for field in fields if fields[field] != board['seen'][field]), None)


def due_writes(cfg, data):
    """A DueWrite for each task where the board is not known to be up to the record. For a done task only the status
    counts. A person's task is never here, nor one that has not started or has left the Story; one that no sync has seen
    has no `board`, and `next` asks for the sync. The Story's assignees count from its first question on. It comes
    first, and they do: a question goes out, and the person is taken off again, also when a person changed a subtask or
    the Story's status. Only a write of that status without an answer, when somebody changed the Story since, holds them
    back. When the team gives the Story up, its subtasks stay as they are. A status that a person `kept` is due as it
    is."""
    question, members = open_question(data), cfg['paca']['members']
    items = [(t['key'], t, TASK_TO_BOARD[status_of(t)]) for t in data['tasks'] if not is_being_given_up(data)
             and not is_human(t) and t['status'] != TaskStatus.TODO and t.get('board') and not t.get('detached')]
    rows = []
    for key, item, board_status in [(data['story'], data, data['board_status'])] + items:
        assignee, fields = None, {'status': status_name(cfg, board_status)}
        if item is data and 'asked' in item['board']:
            who = [question['person']] if question and question['person'] else []
            assignee = ' and '.join([agent_name(cfg['team']['name'], TeamRole.CONDUCTOR)] + who)
            fields = {'assignees': sorted([members[TeamRole.CONDUCTOR]] + who), **fields}
        elif item is not data and board_status != BoardStatus.DONE:
            role = acting(cfg, item, STATUS_JOB[item['status']])
            assignee, fields['assignees'] = agent_name(cfg['team']['name'], role), [members[role]]
        if 'kept' in item['board']:
            fields['status'] = item['board']['seen']['status']
        if is_being_given_up(data) or 'sent' in item['board'] or next_field(item['board'], fields) \
                or item is data and has_unposted_question(data):
            rows.append(DueWrite(key, item['board'], fields, assignee))
    return rows


def write_field(cfg, data, paca, key, board, field, value, task):
    """One write. The record holds it as `sent` from just before until its outcome is known, and a 403 as `refused`
    until the next try."""
    write = {'status': paca.set_status, 'assignees': paca.set_assignees}[field]
    board['sent'] = {'field': field, 'value': value, 'version': task['version']}
    board.pop('refused', None)
    write_record(cfg, data)
    try:
        write(key, value, task['status'], task['assignees'], task['version'])
        board['seen'][field] = value
    except PacaError as exc:
        if exc.outcome != WriteOutcome.UNKNOWN:
            del board['sent']
        if exc.status == 403:
            board['refused'] = True
        raise
    del board['sent']


def post_question(cfg, data, paca, board, fields):
    """Post the question on the Story, if it is not there yet. The person counts as on the Story only when
    they are added or found there after this: who left before has not answered it. An earlier try that gets
    through only after this look for its comment leaves the text there twice: Paca knows no key for one."""
    question = open_question(data)
    read_story(cfg, data, paca)      # before its comments: those of a deleted one cannot be read
    if question['person'] and question['person'] not in [m['id'] for m in paca.members() if m['kind'] == 'human']:
        raise PacaError(0, f"{question['person']} is no human member of the project", WriteOutcome.CONFLICT)
    comments = paca.comments(data['story'])
    question['comment'] = find_posted_comment(question, comments)
    if not question['comment']:
        read_before_write(cfg, data, paca, data['story'], board, fields, 'question')
        question['before'] = [c['id'] for c in comments]
        board['seen']['assignees'] = [a for a in board['seen']['assignees'] if a != question['person']]
        write_record(cfg, data)
        question['comment'] = paca.add_comment(data['story'], question['text'])
    question['at'] = now()


def drop_kept_statuses(cfg, data):
    """A status that a person `kept` counts only until the work takes its next step."""
    for item, step in [(data, data['board_status'])] + [(t, t['status']) for t in data['tasks']]:
        if (item.get('board') or {}).get('kept', {'step': step})['step'] != step:
            del item['board']['kept']
            write_record(cfg, data)


def next_write(data, due, last_look):
    """What to write next for a task: 'question', 'assignees' or 'status', or None when nothing is left. A write without
    an answer, and the last look at a Story that is given up, count as 'status': the look before it settles them."""
    if due.key == data['story'] and has_unposted_question(data):
        return 'question'
    if field := next_field(due.board, due.fields):
        return field
    return 'status' if last_look or 'sent' in due.board else None


def words_for(due, field, question):
    """What was to be written, in the words of the note about a write that failed."""
    if field == 'status':
        return f"the status {due.fields['status']!r}"
    if field == 'assignees':
        return f'the assignee {due.assignee}'
    if question['person']:
        return f"the question to {question['person']}"
    return 'the comment that the team gives it up'


def stop_over_refusal(data, due, exc, note):
    """The rule kept here: a refused write is a stop. One that is there keeps its own question. Giving up asks none, so
    it says what is in the way. What a person `changed` stays with the stop as it was found first, for
    `resume --keep`."""
    taken = taken_by_person(data)       # before the stop begins: it is about one that was open already
    if not data.get('blocked') or is_being_given_up(data):
        begin_stop(data, StopReason.HUMAN_DECISION if exc.outcome else StopReason.INFRASTRUCTURE, note)
        set_board_status(data)
        print(f"BLOCKED {data['story']} reason={data['blocked']['reason']}")
    if not isinstance(exc, TaskChanged):
        return
    found = taken.get(due.key, exc.found)
    if due.key == data['story'] and found['assignees'] == due.board['seen']['assignees']:
        found = {'status': found['status']}     # the team changes the others itself, to ask a person
    data['blocked'].setdefault('changed', {'key': due.key, 'found': found})


def record_failure(cfg, data, due, field, question, exc):
    """Say and record that a write failed. Returns BOARD_REFUSED, or BOARD_BEHIND when the next command tries again."""
    note = f'{due.key} was to have {words_for(due, field, question)}: {exc}'
    if question and (field != 'status' or is_being_given_up(data)):
        question['failed'] = note
    refused = exc.outcome == WriteOutcome.CONFLICT or 400 <= exc.status < 500
    if refused:
        print(f'BOARD_REFUSED {note}')
        stop_over_refusal(data, due, exc, note)
    else:
        print(f'BOARD_BEHIND {note}\nhint: the next command tries again')
    write_record(cfg, data)
    return 'BOARD_REFUSED' if refused else 'BOARD_BEHIND'


def write_task(cfg, data, due):
    """Write one field of a task after the other, until none is due. Returns None, BOARD_BEHIND or BOARD_REFUSED."""
    question = open_question(data) if due.key == data['story'] else None
    last_look = is_being_given_up(data)      # it is given up only when one more look finds nothing left to write
    while field := next_write(data, due, last_look):
        try:
            paca = Paca(cfg)
            if field == 'question':
                post_question(cfg, data, paca, due.board, due.fields)
            else:
                last_look = last_look and bool(next_field(due.board, due.fields))
                task = read_before_write(cfg, data, paca, due.key, due.board, due.fields, field)
                if next_field(due.board, due.fields) == field:      # the look may have settled it
                    write_field(cfg, data, paca, due.key, due.board, field, due.fields[field], task)
            if question:
                question.pop('failed', None)
            write_record(cfg, data)
        except PacaError as exc:
            return record_failure(cfg, data, due, field, question, exc)
    return None


def close_given_up(cfg, data):
    end_without_merge(cfg, data, StoryEnd.GIVEN_UP, open_question(data)['text'])
    write_record(cfg, data)


def write_what_is_due(cfg, data):
    """Write to Paca what is due by the record, which is saved already, one field at a time. The first write
    that fails ends it. Returns None, BOARD_BEHIND or BOARD_REFUSED.

    The way out of every stop here is to put the task right on the board, as the note says, and then
    `resume`. After a lost answer nothing tells a write that was taken back from one that was not done
    and an edit of, say, the title: then a person sets that one field by hand. While a person has the Story
    stopped on the board nothing is written; what is due then is made up after `sync` ended that stop."""
    if not board_on(cfg) or data['state'] in CLOSED or stopped_on_board(data):
        return None
    drop_kept_statuses(cfg, data)
    for due in due_writes(cfg, data):
        if trouble := write_task(cfg, data, due):
            return trouble
    if is_being_given_up(data):
        close_given_up(cfg, data)
    return None


def post_stop_reason(cfg, data):
    """Post the comment that says why the Story is stopped, if it is due and not there yet. Called after
    write_what_is_due(), also when that ended at a refused write, and only where the command ends no stop any more.
    A failure here is no stop and no trouble for the command: the next one looks for the comment and tries again."""
    reason_comment = unposted_reason_comment(data)
    if not reason_comment or not board_on(cfg) or stopped_on_board(data):
        return
    try:
        paca = Paca(cfg)
        read_story(cfg, data, paca)      # before its comments: those of a deleted one cannot be read
        comments = paca.comments(data['story'])
        reason_comment['comment'] = find_posted_comment(reason_comment, comments)
        if not reason_comment['comment']:
            if 'before' not in reason_comment:
                reason_comment['before'] = [c['id'] for c in comments]
                stop_besides_refinement(data).setdefault('reason_comments', []).append(reason_comment)
            write_record(cfg, data)
            read_story(cfg, data, paca)  # again: a person may have stopped or taken it while they were read
            reason_comment['comment'] = paca.add_comment(data['story'], reason_comment['text'])
        write_record(cfg, data)
    except PacaError as exc:
        print(f"BOARD_BEHIND {data['story']} was to have the comment that says why it is stopped: {exc}\n"
              'hint: the next command tries again')
