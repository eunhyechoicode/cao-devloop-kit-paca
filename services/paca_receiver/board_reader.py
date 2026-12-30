"""The board reader of devloop-paca-receiver, a thread beside the server. Library only.

It takes the board events out of the queue, and it alone runs the pass that reads the board and tells the conductor of
the next Story, an answer or a stop (handover.py): after a board event, at the start, when a Story on this machine
ended (it looks at the records every CHECK_EVERY_SECONDS), when the clearing before a Story can take its next step (it
looks at that as often), and every read_interval_seconds, because a board event can get lost. All board events that
wait lead to one read. One that comes during a read leads to one more: it may be about something that this read did not
see.

Each new comment among the board events goes to start_by_comment.py before the board is read, because it may start a
draft: this read then finds the started Story. The board reader waits until that start has ended.

It also reads the settings again at each turn, after the wait for a board event, and all that it does in this turn works
with them.

The start of a draft from a chat (start_draft.py) reads the board too, outside the queue.
"""
import json
import queue
import threading
import time
from enum import Enum

from shared.connections import CHECK_EVERY_SECONDS
from shared.story.records import open_stories
from services.paca_receiver.clearing_before_story import clearing_can_go_on
from services.paca_receiver.handover import read_board_and_hand_over
from services.paca_receiver.receiver_log import write_log
from services.paca_receiver.start_by_comment import start_by_comment


class ReadReason(Enum):
    """Why the board is read, in the words of the log."""
    START = 'the start'
    STORY_ENDED = 'a Story ended'
    BOARD_EVENT = 'a board event'
    INTERVAL = 'the interval'
    CLEARING_GOES_ON = 'the clearing goes on'


def start_board_reader(settings_reader, store, board_events):
    threading.Thread(target=board_reader_loop, args=(settings_reader, store, board_events), name='board-reader',
                     daemon=True).start()


def board_reader_loop(settings_reader, store, board_events):
    """The one place that runs the pass of handover.py, which reads the board and hands over."""
    open_stories_before, last_read_at, clearing_waits_for = set(), None, None
    while True:
        try:
            events_of_this_turn = wait_for_board_events(store, board_events)
            cfg = settings_for_this_turn(settings_reader, store)
            start_drafts_by_comments(cfg, store, events_of_this_turn)
            open_stories_now = set(open_stories(cfg))
            ended_stories, open_stories_before = open_stories_before - open_stories_now, open_stories_now
            for key in sorted(ended_stories):
                write_log(store, f'{key} ended')
            reason_to_read = why_read_the_board(cfg, last_read_at, ended_stories, events_of_this_turn,
                                                clearing_waits_for)
            if reason_to_read:
                write_log(store, f'the board is read: {reason_to_read.value}')
                last_read_at = time.monotonic()
                clearing_waits_for = read_board_and_hand_over(cfg, store)
        except Exception as exc:  # noqa: BLE001 - one bad read must not end the board reader
            write_log(store, f'the board reader goes on after an error: {exc!r}')


def settings_for_this_turn(settings_reader, store):
    """The last good settings also when the reading itself fails: the board events of this turn are taken already."""
    try:
        return settings_reader.settings_for_this_round()
    except Exception as exc:  # noqa: BLE001 - whatever it is, the last good settings are there
        write_log(store, f'the settings were not read again, the last good ones stay: {type(exc).__name__}: {exc}')
        return settings_reader.last_good


def wait_for_board_events(store, board_events):
    """Waits up to CHECK_EVERY_SECONDS for a board event. Returns all that wait then, an empty list when none came."""
    events_of_this_turn = []
    try:
        board_event = board_events.get(timeout=CHECK_EVERY_SECONDS)
        while True:
            events_of_this_turn.append(board_event)
            write_log(store, f'board event {json.dumps(board_event)}')
            board_event = board_events.get_nowait()
    except queue.Empty:
        return events_of_this_turn


def start_drafts_by_comments(cfg, store, events_of_this_turn):
    """Has each new comment checked, which starts the draft that it asks for. An error with one of them ends neither the
    check of the others nor the turn."""
    for board_event in events_of_this_turn:
        if board_event.get('event') != 'task.comment.added':
            continue
        try:
            start_by_comment(cfg, store, board_event['task_id'], board_event['comment_id'])
        except Exception as exc:  # noqa: BLE001 - whatever it is, the other comments and the board have to be read
            write_log(store, f"the check of the comment {board_event['comment_id']} ended with an error: {exc!r}")


def why_read_the_board(cfg, last_read_at, ended_stories, events_of_this_turn, clearing_waits_for):
    """The first ReadReason that holds, or None. `last_read_at` is the time of the last read, None before the first."""
    if last_read_at is None:
        return ReadReason.START
    if ended_stories:
        return ReadReason.STORY_ENDED
    if events_of_this_turn:
        return ReadReason.BOARD_EVENT
    if time.monotonic() >= last_read_at + cfg['paca_receiver']['read_interval_seconds']:
        return ReadReason.INTERVAL
    if clearing_waits_for and clearing_can_go_on(cfg, clearing_waits_for):
        return ReadReason.CLEARING_GOES_ON
    return None
