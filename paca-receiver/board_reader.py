"""The board reader of paca-receiver, a thread beside the server. Library only.

It takes the board events out of the queue, and it alone reads the board and tells the conductor of the next Story, an
answer or a stop (handover.py): after a board event, at the start, when a Story on this machine ended (it looks at the
records every CHECK_EVERY_SECONDS), when the clearing before a Story can take its next step (it looks at that as often),
and every read_interval_seconds, because a board event can get lost. All board events that wait lead to one
read. One that comes during a read leads to one more: it may be about something that this read did not see.
"""
import json
import os
import queue
import sys
import threading
import time
from enum import Enum

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
from story_store import open_stories  # noqa: E402
from handover import goes_on, read_board_and_hand_over  # noqa: E402
from receiver_log import write_log  # noqa: E402

CHECK_EVERY_SECONDS = 5     # seconds between two looks at the records of this machine


class ReadReason(Enum):
    """Why the board is read, in the words of the log."""
    START = 'the start'
    STORY_ENDED = 'a Story ended'
    BOARD_EVENT = 'a board event'
    INTERVAL = 'the interval'
    CLEARING_GOES_ON = 'the clearing goes on'


def start_board_reader(cfg, store, board_events):
    threading.Thread(target=board_reader_loop, args=(cfg, store, board_events), name='board-reader',
                     daemon=True).start()


def board_reader_loop(cfg, store, board_events):
    """The one place that reads the board."""
    running, due, waits = set(), None, None
    while True:
        try:
            events_came, still = wait_for_board_events(store, board_events), set(open_stories(cfg))
            ended, running = running - still, still
            for key in sorted(ended):
                write_log(store, f'{key} ended')
            reason_to_read = why_read_the_board(cfg, due, ended, events_came, waits)
            if reason_to_read:
                write_log(store, f'the board is read: {reason_to_read.value}')
                due = time.monotonic() + cfg['paca_receiver']['read_interval_seconds']
                waits = read_board_and_hand_over(cfg, store)
        except Exception as exc:  # noqa: BLE001 - one bad read must not end the board reader
            write_log(store, f'the board reader goes on after an error: {exc!r}')


def wait_for_board_events(store, board_events):
    """Waits up to CHECK_EVERY_SECONDS for a board event and takes all that wait then. Was there one?"""
    found = False
    try:
        board_event = board_events.get(timeout=CHECK_EVERY_SECONDS)
        while True:
            found = True
            write_log(store, f'board event {json.dumps(board_event)}')
            board_event = board_events.get_nowait()
    except queue.Empty:
        return found


def why_read_the_board(cfg, due, ended, events_came, waits):
    """The first ReadReason that holds, or None. `due` is the time of the next regular read, None before the first."""
    if due is None:
        return ReadReason.START
    if ended:
        return ReadReason.STORY_ENDED
    if events_came:
        return ReadReason.BOARD_EVENT
    if time.monotonic() >= due:
        return ReadReason.INTERVAL
    if waits and goes_on(cfg, waits):
        return ReadReason.CLEARING_GOES_ON
    return None
