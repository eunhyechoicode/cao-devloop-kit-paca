"""The comment reader of devloop-paca-receiver, a thread beside the server and the board reader. Library only.

It takes the board events of new comments out of a queue of their own and handles one after the other, so a comment that
starts a draft does not wait for the board reader, which is busy for minutes while it clears the sessions.
start_by_comment.py decides and starts the draft. After that the board reader gets a board event of the kit's own, and a
person hears from tell_failed_start.py when their comment did not start it.

It works with the settings that the board reader read last, as a request does.
"""
import json
import queue
import threading

from services.paca_receiver.receiver_log import write_log
from services.paca_receiver.start_by_comment import start_by_comment
from services.paca_receiver.tell_failed_start import tell_failed_start


def start_comment_reader(settings_reader, store, new_comments, board_events):
    threading.Thread(target=comment_reader_loop, args=(settings_reader, store, new_comments, board_events),
                     name='comment-reader', daemon=True).start()


def comment_reader_loop(settings_reader, store, new_comments, board_events):
    while True:
        new_comment = new_comments.get()
        try:
            handle_comment(settings_reader.last_good, store, new_comment, board_events)
        except Exception as exc:  # noqa: BLE001 - whatever it is, the next comment has to be handled
            write_log(store, f"the check of the comment {new_comment['comment_id']} ended with an error: {exc!r}")


def handle_comment(cfg, store, new_comment, board_events):
    """Starts the draft that this comment asks for. The board read comes before a person is told, which can fail."""
    ended_start = start_by_comment(cfg, store, new_comment['task_id'], new_comment['comment_id'])
    if not ended_start:
        return
    result = ended_start.answer['result']
    if result in ('started', 'unknown'):
        have_board_read(store, board_events, ended_start.task_id)
    if result != 'started':
        tell_failed_start(cfg, store, new_comment['comment_id'], ended_start)


def have_board_read(store, board_events, task_id):
    """Gives the board reader an event that Paca does not have: Paca's own may have come too early, or get lost."""
    board_event = {'event': 'start_by_comment', 'task_id': task_id}
    try:
        board_events.put_nowait(board_event)
    except queue.Full:
        write_log(store, f'{board_events.maxsize} board events wait already, this one is lost: '
                         f'{json.dumps(board_event)}')
