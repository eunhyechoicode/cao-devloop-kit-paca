"""The stop of a Story, `blocked` in its record: how it begins and ends, the question to a person that waits in it, and
the comment that says why the Story is stopped. Also the end of a Story without a merge. shared/story/status.py has the
reasons, StopReason. These functions change the record that they are given and write no file. Library only.

A Story stops once at a time, with one exception: a person sets it to Refinement on the board while it is stopped
already. The stop for that lies over the other one, which waits in it as `under`.
"""
import sys

from shared.paca.statuses import BoardStatus
from shared.story.record_questions import task_under_way
from shared.story.records import add_to_history, now
from shared.story.status import StopReason, StoryState
from shared.story.story_on_board import stopped_on_board
from shared.team.roles import TeamRole
from shared.team.story_sessions import end_sessions


def stop_besides_refinement(data):
    """The stop that is no person's Refinement, also when one lies over it, or None."""
    return data['blocked']['under'] if stopped_on_board(data) else data.get('blocked')


def set_stop_besides_refinement(data, blocked):
    if stopped_on_board(data):
        data['blocked']['under'] = blocked
    else:
        data['blocked'] = blocked


def open_question(data):
    """The question to a person that waits for an answer, or None: the `person`, the `text`, the id of its
    `comment` and the time `at` which it was posted, and what `failed` when the last try to ask did.
    Without a person it asks nobody: it is the comment with which the team gives the Story up."""
    return (stop_besides_refinement(data) or {}).get('question')


def is_being_given_up(data):
    question = open_question(data)
    return bool(question) and not question['person']


def has_unposted_question(data):
    question = open_question(data)
    return bool(question) and not question['comment']


def unposted_reason_comment(data):
    """The comment that says why the Story is stopped, as long as the board is not known to have it, else None: its
    `text` and, after the first try, the ids of the comments that were there `before` that. Its own id then becomes its
    `comment`. None is due for what the question says itself, for giving the Story up and for a person's Refinement."""
    stop, question = stop_besides_refinement(data), open_question(data)
    if not stop or is_being_given_up(data):
        return None
    reason_and_note = f"{stop['reason']}: {stop['note']}"
    if question and question['text'] == reason_and_note:
        return None
    text = (f'The Story is stopped. {reason_and_note}\n\n'
            'This is no question, so no comment answers it: the Story waits until the reason above is settled and the '
            'conductor goes on with it.')
    tried = next((c for c in stop.get('reason_comments', []) if c['text'] == text), {'text': text, 'comment': None})
    return None if tried['comment'] else tried


def begin_stop(data, reason, note, person=None):
    """Stop the Story. `state` stays as it is, so devloop-pr-watch keeps watching an open pull request. With a
    person, the note is a question to them. One that waits stays, and once its posting was tried no other
    one is asked."""
    earlier = {} if reason == StopReason.REFINEMENT else stop_besides_refinement(data) or {}
    question, text = earlier.get('question'), f'{reason}: {note}'
    if person and question and 'before' in question:
        if (question['person'], question['text']) != (person, text):
            sys.exit(f"REFUSED {data['story']} waits for an answer of {question['person']} to {question['text']!r}\n"
                     'hint: run devloop story resume with the answer first, or with --answered-in-chat when that '
                     'question is no longer wanted')
    elif person:
        question = {'person': person, 'text': text, 'comment': None}
        data['board']['asked'] = True      # from now on the Story's assignees are due
    task = task_under_way(data)
    # The same reason again is the same stop with a better note: devloop-pr-watch alerts once for each `at`.
    since = (earlier.get('at') if earlier.get('reason') == reason else None) or now()
    blocked = {
        'reason': reason, 'note': note, 'at': since,
        'resume': BoardStatus.DONE,   # after the merge nothing is built again; before it, set_board_status says where
        'step': earlier.get('step') or (f"{task['key']}:{task['status']}" if task else
                                        ('after-merge' if data.get('merged') else 'pr' if data.get('pr') else 'tasks')),
        'task': task['key'] if task else None,
        'head': (task or {}).get('head') or data.get('pr_head'), 'pr': data.get('pr'),
    }
    if question:
        blocked['question'] = question
    if earlier.get('changed'):
        blocked['changed'] = earlier['changed']
    if earlier.get('reason') == reason and 'reason_comments' in earlier:
        blocked['reason_comments'] = earlier['reason_comments']
    if reason == StopReason.REFINEMENT:
        data['blocked'] = dict(blocked, under=data.get('blocked'))
    else:
        set_stop_besides_refinement(data, blocked)
    add_to_history(data, 'block', reason=reason, note=note)


def end_stop(cfg, data):
    """Nothing is asked any more. The person may be on the Story although the team did not get to add them, so
    it is looked at once more when the conductor is all that is known to be there."""
    question, seen = open_question(data), data['board']['seen']
    conductor_alone = [cfg['paca']['members'][TeamRole.CONDUCTOR]]
    if question and seen['assignees'] == conductor_alone:
        seen['assignees'] = sorted(conductor_alone + [question['person']])
    set_stop_besides_refinement(data, None)


def end_without_merge(cfg, data, how, found):
    """The Story ends without a merge: the team gave it up, a person took it over, or Paca no longer has it.
    `state` is `abandoned` for all three, the word that the merge gate, devloop-pr-watch and devloop-paca-receiver
    know."""
    data.update(state=StoryState.ABANDONED, blocked=None, ended={'how': how, 'found': found, 'at': now()})
    add_to_history(data, 'close', result=StoryState.ABANDONED, how=how)
    end_sessions(cfg, data)
