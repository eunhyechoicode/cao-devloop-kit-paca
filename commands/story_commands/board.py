"""What the commands of devloop story share when they read the board, or need a write to it to be through. What is read
and written there stands in shared/story/read_board.py and shared/story/write_board.py. Library only."""
import sys
from contextlib import contextmanager

from shared.paca.api import PacaError
from shared.paca.statuses import BoardStatus
from shared.story.status import StopReason
from shared.story.stops import end_stop, is_being_given_up, stop_besides_refinement
from shared.story.write_board import post_stop_reason, write_what_is_due


@contextmanager
def reading(key):
    """Around every read of the board: when it fails, the command ends before anything is recorded."""
    try:
        yield
    except PacaError as exc:
        sys.exit(f'PACA_UNREADABLE {key}: {exc}\nhint: nothing was recorded; try again')


@contextmanager
def writing_first(cfg, data):
    """Around the look of a command at the board: first what is missing there. Why the Story is stopped is posted here
    only when the command ends in here: what it finds on the board may end the stop."""
    try:
        if write_what_is_due(cfg, data) == 'BOARD_REFUSED':
            sys.exit(11)
        yield
    except SystemExit:
        post_stop_reason(cfg, data)
        raise


def give_up(cfg, data):
    """Bring the end to the board, and exit when that is not through. Only then the Story is closed: until
    then it stays stopped, for a reason that no approval lifts at the merge gate."""
    if not is_being_given_up(data):
        blocked = data['blocked'] = stop_besides_refinement(data) or data['blocked']
        end_stop(cfg, data)
        text = f"The team gives this Story up. {blocked['reason']}: {blocked['note']}"
        data['blocked'] = dict(blocked, reason=StopReason.HUMAN_DECISION,
                               question={'person': None, 'text': text, 'comment': None})
        data['board']['asked'], data['board_status'] = True, BoardStatus.REFINEMENT
    trouble = write_what_is_due(cfg, data)
    if is_being_given_up(data):
        print(f"REPORT_PENDING {data['story']} is not given up on the board yet")
        sys.exit(11 if trouble == 'BOARD_REFUSED' else 9)
