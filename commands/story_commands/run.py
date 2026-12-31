"""What every command of devloop story that changes a record does before and after its own function. Library only."""
import os
import sys
from contextlib import contextmanager

from commands.story_commands.board import give_up
from commands.story_commands.pull_request_on_board import show_pull_request
from shared.settings import board_on
from shared.story.kept_turn_off import take_over_kept_turn_off
from shared.story.next_step import NextStep, closed_as, next_step
from shared.story.read_board import StoryLost, StoryStopped
from shared.story.records import auto_merge_locked, now, read_record, records_locked, write_record
from shared.story.status import CLOSED, StopReason
from shared.story.stops import begin_stop, end_without_merge, is_being_given_up
from shared.story.story_on_board import set_board_status, stopped_on_board
from shared.story.task_status import UnknownStatus
from shared.story.write_board import post_stop_reason, write_what_is_due


@contextmanager
def refusing_unknown_status():
    """Around a command: a task whose status is none ends it with one line."""
    try:
        yield
    except UnknownStatus as exc:
        sys.exit(f'UNKNOWN_STATUS {exc}')


def read_the_record(cfg, args, data):
    data.update(read_record(cfg, args.story))


def finish_giving_up(cfg, args, data):
    if is_being_given_up(data):
        give_up(cfg, data)


def refuse_closed(cfg, args, data):
    if data.get('state') in CLOSED:
        sys.exit(f"REFUSED {args.story} is closed ({closed_as(data)}): new work is a new Story")


def refuse_opened_without_board(cfg, args, data):
    if board_on(cfg) and not data.get('story_id') and data['state'] not in CLOSED:
        sys.exit(f'REFUSED {args.story} was opened with the board off: Paca does not have it\n'
                 'hint: set paca.enabled to false until it is closed')


STEPS_BEFORE = (read_the_record, finish_giving_up, refuse_closed, refuse_opened_without_board)


def save(cfg, data):
    set_board_status(data)
    write_record(cfg, data)


def stop_for_refinement(cfg, data, line, note):
    """A person set the Story to Refinement on the board. `line` is the command's own, when it was done before that."""
    begin_stop(data, StopReason.REFINEMENT, note)
    if line.startswith('VERIFY '):
        data.pop('verify_sent', None)     # this request does not go out
    save(cfg, data)


def say_what_is_in_the_way(cfg, args, data, line):
    """Returns the line to print for the command: another one when it hands work over and the Story is stopped on the
    board."""
    word, _ = next_step(cfg, data)
    if word == NextStep.DISARM:
        print(f'DISARM run KIT/bin/devloop merge_gate --story {args.story} --disarm now: auto-merge is still on')
    if not stopped_on_board(data):
        return line
    print(f"BLOCKED {args.story} reason=REFINEMENT {data['blocked']['note']}")
    if ' to=' in line or line.startswith('VERIFY '):
        return f'RECORDED {args.story} hand nothing over now: `next` says what to send when the Story goes on'
    return line


def note_last_action(cfg):
    """The conductor's last action, for devloop-pr-watch's "conductor idle without acting" check."""
    with open(os.path.join(cfg['state_dir'], 'conductor-last-action'), 'w') as fh:
        fh.write(now() + '\n')


def run_command(cfg, args, do, leaves_out=()):
    """`do` is the command's function: do(cfg, args, data) changes the record and returns (line to print, exit code).
    `leaves_out` are the steps before it, and `save`, that are not for this command."""
    data, line, code, trouble = {}, '', 0, None
    with records_locked(cfg), refusing_unknown_status():
        with auto_merge_locked(cfg):
            take_over_kept_turn_off(cfg, args.story)
        try:
            for step in STEPS_BEFORE:
                if step not in leaves_out:
                    step(cfg, args, data)
            line, code = do(cfg, args, data)
            if save not in leaves_out:
                save(cfg, data)
            trouble = write_what_is_due(cfg, data)
            post_stop_reason(cfg, data)
            if not trouble:
                show_pull_request(cfg, data)
        except StoryStopped as stopped:
            stop_for_refinement(cfg, data, line, stopped.found)
            code = 11
        except StoryLost as lost:
            end_without_merge(cfg, data, lost.how, lost.found)
            write_record(cfg, data)
            line, code = f'{lost.how.upper()} {args.story} {lost.found}', 12
        line = say_what_is_in_the_way(cfg, args, data, line)
        note_last_action(cfg)
    if line:     # not when the command was not done
        print(line)
    sys.exit(code or (11 if trouble == 'BOARD_REFUSED' else 0))
