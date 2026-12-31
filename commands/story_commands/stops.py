"""Stopping a Story and going on: the commands block and resume of devloop story. How a stop begins and ends in the
record stands in shared/story/stops.py. Library only."""
import sys

from commands.story_commands.board import reading
from commands.story_commands.tasks import find_task
from shared.paca.api import Paca
from shared.paca.statuses import BoardStatus
from shared.settings import board_on
from shared.story.compare_subtasks import classify, on_board
from shared.story.read_board import TaskChanged, find_answer, names_of, read_before_write
from shared.story.record_questions import open_human, taken_by_person
from shared.story.records import add_to_history, now
from shared.story.status import StopReason, TaskOwner, TaskStatus
from shared.story.stops import begin_stop, end_stop, open_question, stop_besides_refinement
from shared.story.story_on_board import status_name
from shared.story.write_board import post_stop_reason, write_what_is_due
from shared.team.roles import TeamRole


def do_block(cfg, args, data):
    if args.ask and not board_on(cfg):
        sys.exit('REFUSED --ask needs the board')
    begin_stop(data, args.reason, args.note, args.ask)
    return f'BLOCKED {args.story} reason={args.reason}', 0


def take_repairs(cfg, data):
    """For `resume`: take over what a person changed on a subtask because Paca `refused` the write to it. Only two
    changes are that: its status, when that was Refinement, and its assignees, when an account was on it that is none
    of the team's. With any other change the record stays, and the look before the write names the difference."""
    team, done = set(cfg['paca']['members'].values()), status_name(cfg, BoardStatus.DONE)
    for key, board in [(t['key'], t['board']) for t in data['tasks']
                       if 'refused' in (t.get('board') or {}) and not t.get('detached')]:
        with reading(key):
            found, seen = on_board(Paca(cfg).task(key)), board['seen']
        moved = seen['status'] == status_name(cfg, BoardStatus.REFINEMENT) and found['status'] not in ('', done)
        freed = not team.issuperset(seen['assignees']) and team.issuperset(found['assignees'])
        if (moved or found['status'] == seen['status']) and (freed or found['assignees'] == seen['assignees']):
            board['seen'] = found


def change_to_keep(data, key):
    """How the task was found when the Story stopped over a person's change of it: as the stop has it, or a sync, when
    one found the subtask taken by a person first. Exits when the Story is not stopped over a change of this task."""
    changed, taken = stop_besides_refinement(data).get('changed') or {}, taken_by_person(data)
    if changed.get('key') == key:
        return changed['found']
    if key in taken:
        return taken[key]
    sys.exit(f"REFUSED {data['story']} is not stopped over a change of {key}\n"
             'hint: run devloop story sync, or devloop story resume without --keep: they name what is in the way')


def read_change(cfg, data, paca, key, board):
    """(how the task is now, or None when it is no work item any more; what is changed). Exits when it is as the team
    left it."""
    fields = {'assignees': [cfg['paca']['members'][TeamRole.CONDUCTOR]]} if 'asked' in board else {}
    try:
        read_before_write(cfg, data, paca, key, board, fields, 'status')
    except TaskChanged as exc:
        return exc.found, str(exc)
    sys.exit(f'REFUSED {key} is as the team left it: run devloop story resume without --keep')


def why_assignees_cannot_stay(cfg, paca, board, found, kinds, is_story):
    """Why the assignees are not those that the team left, or wanted by a write without an answer, or None."""
    sent = board.get('sent') or {}
    left = sent['value'] if sent.get('field') == 'assignees' else board['seen']['assignees']
    if found['assignees'] in (left, board['seen']['assignees'] if is_story else left):
        return None
    _, both = classify(cfg, {'assignees': {a: kinds.get(a) for a in found['assignees']}})
    return (f"it {both or 'has other assignees, and only one person alone on an unfinished subtask can stay'}; "
            f'set its assignees to {names_of(paca, left)}')


def why_status_cannot_stay(cfg, board, found, is_done, is_story, becomes_theirs):
    """Why the status that a person gave the task contradicts the record, or None."""
    done = status_name(cfg, BoardStatus.DONE)
    if not found['status']:
        return 'it has no status; give it one'
    if is_story and found['status'] == status_name(cfg, BoardStatus.REFINEMENT):
        return 'a Story in Refinement is stopped; devloop story sync ends that when a person has set the status back'
    if found['status'] == done and not is_done:
        return (f"Done comes from {'the merge' if is_story else 'the review and the filter of its commit'}; give it "
                'another status' + ('' if is_story else ', and Done again when it is their task in the record'
                                    if becomes_theirs else ', or take it off the Story when nobody wants it'))
    if is_done and found['status'] != done:
        return (f"its work is done, and the board has to say so; set it to {board['seen']['status']!r} again and run "
                'devloop story resume without --keep')
    return None


def hand_to_person(data, item, paca, found, word):
    """The subtask becomes the task of the person who took it. Its commits then count for no review, so the gate names
    them."""
    key = item['key']
    item.update(owner=TaskOwner.HUMAN, status=TaskStatus.TODO,
                board={'seen': found, 'taken': {'word': word, 'at': now()}})
    add_to_history(data, 'keep', task=key, field='assignees', value=found['assignees'], word=word)
    print(f"KEPT {key} owner=human assigned to {names_of(paca, found['assignees'])} word={word}")


def keep_status(data, key, board, found, step, word):
    """The status is then what the team left, and `kept` until the task's own status, or the Story's, changes in the
    record."""
    board['seen'].update(found)
    for mark in ('sent', 'refused'):
        board.pop(mark, None)
    board['kept'] = {'status': found['status'], 'word': word, 'at': now(), 'step': step}
    if key == data['story']:
        data['board_status'] = step
    add_to_history(data, 'keep', task=key, field='status', value=found['status'], word=word)
    print(f"KEPT {key} status={found['status']!r} word={word}")


def keep(cfg, data, key, word):
    """For `resume --keep`: the status that a person gave the Story or a subtask stays, on their `word`. Only the
    change that the Story stopped over. A subtask that is assigned to one person alone, and not done, becomes theirs, as
    a sync takes over one that was not started. Exits when it cannot stay. Returns None, or the line for a task that was
    changed again: the Story is then stopped over that."""
    stopped_over, is_story = change_to_keep(data, key), key == data['story']
    item, paca = data if is_story else find_task(data, key), Paca(cfg)
    board, step = item['board'], data['blocked']['resume'] if is_story else item['status']
    is_done = data['blocked']['resume'] == BoardStatus.DONE if is_story else item['status'] == TaskStatus.DONE
    with reading(key):
        found, change = read_change(cfg, data, paca, key, board)
        kinds = {m['id']: m['kind'] for m in paca.members()}
    if not found:
        sys.exit(f'REFUSED {key} cannot stay like this: {change}; undo that, or run devloop story drop-task when a '
                 'person says that it goes')
    becomes_theirs = not is_done and [kinds.get(a) for a in found['assignees']] == ['human']
    why_not = (None if becomes_theirs else why_assignees_cannot_stay(cfg, paca, board, found, kinds, is_story)) \
        or why_status_cannot_stay(cfg, board, found, is_done, is_story, becomes_theirs)
    if why_not:
        sys.exit(f'REFUSED {key} cannot stay like this: {why_not}')
    state = {'status': found['status']} if is_story else found     # the Story's assignees are the team's own here
    if state != stopped_over:
        end_stop(cfg, data)
        begin_stop(data, StopReason.HUMAN_DECISION, f'{key} was changed again: {change}')
        stop_besides_refinement(data)['changed'] = {'key': key, 'found': state}
        return f'NOT_KEPT {key} was changed again since the Story stopped: {change}'
    if becomes_theirs:
        hand_to_person(data, item, paca, found, word)
    else:
        keep_status(data, key, board, found, step, word)
    return None


def read_answer(cfg, args, data):
    """The answer to the question that waits: `in chat`, or what find_answer() found. None when no question waits. Exits
    while there is no answer, and when --keep comes without the person's word."""
    question = open_question(data)
    comment = args.keep[1] if args.keep and args.keep[1] != 'chat' else None
    if args.keep and not board_on(cfg):
        sys.exit('REFUSED --keep needs the board')
    if args.keep and not comment and (comment == '' or question and not args.answered_in_chat):
        sys.exit("REFUSED --keep needs the person's word: the id of their comment, or `chat`, which needs "
                 '--answered-in-chat while a question waits')
    if comment and not question:
        sys.exit(f'REFUSED comment {comment} answers no question: ask the person with devloop story block --ask '
                 'first, or in chat')
    if not question:
        return None
    with reading(args.story):
        answer = ('in chat' if args.answered_in_chat and not comment else
                  find_answer(cfg, data, Paca(cfg), comment)[1])
    if comment and not answer:
        sys.exit(f'REFUSED comment {comment} is none by a human member on {args.story} after the question')
    if not answer:
        trouble = write_what_is_due(cfg, data)       # the question itself may not be there yet
        post_stop_reason(cfg, data)
        print(f'REFUSED {args.story} waits for an answer: no human member commented on it after the '
              f"question, and {question['person']} did not leave it to the conductor\n"
              'hint: --answered-in-chat when the answer came in chat', file=sys.stderr)
        sys.exit(11 if trouble == 'BOARD_REFUSED' else 1)
    if args.merge_allowed and not args.answered_in_chat:
        sys.exit('REFUSED --merge-allowed is the word of the user in chat: it needs --answered-in-chat')
    return answer


def do_resume(cfg, args, data):
    blocked = stop_besides_refinement(data)
    if not blocked and data.get('blocked'):
        sys.exit(f"REFUSED {args.story} is stopped on the board: {data['blocked']['note']}\n"
                 'hint: devloop story sync ends this stop then')
    if not blocked:
        sys.exit(f'REFUSED {args.story} is not blocked')
    waiting_for = [t['key'] for t in open_human(data)] if data.get('merged') else []
    if blocked['reason'] == StopReason.AFTER_MERGE and waiting_for:
        sys.exit(f"HUMAN_OPEN {','.join(waiting_for)}")
    answer = read_answer(cfg, args, data)
    if args.keep:
        not_kept = keep(cfg, data, args.keep[0], 'the user in chat' if args.keep[1] == 'chat' else answer)
        if not_kept:
            return not_kept, 11
    if board_on(cfg):
        take_repairs(cfg, data)
    end_stop(cfg, data)
    data['extra_rounds'] = data.get('extra_rounds', 0) + max(0, args.more_rounds)
    add_to_history(data, 'resume', reason=blocked['reason'], note=args.note, **({'answer': answer} if answer else {}))
    if not data.get('merged'):
        data['sync_due'] = True          # the answer may have been given on the board
        data.pop('verify_sent', None)    # and the request may have died with its agent
        if args.merge_allowed:
            data.pop('auto_merge_off', None)
    elif waiting_for:
        begin_stop(data, StopReason.AFTER_MERGE, 'after the merge: ' + ', '.join(waiting_for))
    return (f"RESUMED {args.story} reason={blocked['reason']} step={blocked.get('step') or '-'}"
            + (f' answer={answer}' if answer else '')
            + (f" waiting_for={','.join(waiting_for)}" if waiting_for else '')), 0
