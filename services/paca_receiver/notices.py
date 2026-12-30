"""What the conductor has to hear about a Story that it works on: that a person answered its question, took the
Story away, stopped it with the status Refinement and set that back, or did their own task after the merge. Library
only.

next_notice() reads the board and writes nothing. What each of these is, is shared/story/read_board.py's rule
(find_answer(), read_story(), is_set_back()) or compare_links(): the conductor runs `devloop story`, which looks again
and decides, so a notice that turns out wrong costs one command. An answer is a comment by somebody whom Paca lists as a
human member of the project now. The author is the one in Paca's list of comments; what a webhook says of who acted
plays no part. Of a comment only the id is told.

Assumed, because the trial did not show it:
- A Story that was deleted is answered with TASK_NOT_FOUND (14 in shared/paca/api.py). The receiver does not use the
  plugin's event task.deleted, so such a stop is told after the next board event or at the interval.
- Paca sends an event when a person is added to or taken off a Story, or comments on it. If it does not, or if the
  event gets lost, the interval finds the answer.
"""
from collections import namedtuple

from shared.story.compare_subtasks import compare_links
from shared.story.record_questions import open_human
from shared.story.story_on_board import stopped_on_board
from shared.paca.statuses import BoardStatus
from shared.story.read_board import StoryLost, StoryStopped, find_answer, is_set_back, read_story, read_subtasks
from shared.story.records import open_stories  # noqa: E402
from shared.story.status import TaskStatus
from shared.story.stops import open_question
from shared.settings import board_on

# `about` tells two notices of one Story apart. All but that of an answer have the time of the last sync in it: a
# sync records what the board shows, so what differs from the record after the next one is new. `first_line` is
# that of the message, `rest` what follows the claim. `held_while_paused`: it is not told while the kit is paused.
Notice = namedtuple('Notice', 'about first_line rest held_while_paused')


def tasks_done_after_merge(cfg, record, paca, story):
    """The keys of the tasks for after the merge that a person has set to Done since the last sync. The subtasks are
    read only when the record has such a task open. Not while a person has the Story stopped on the board: the sync
    that ends the stop finds them too."""
    open_task_keys = [t['key'] for t in open_human(record) if t.get('after_merge')] if record.get('merged') else []
    if not open_task_keys or stopped_on_board(record):
        return []
    changed = compare_links(cfg, record, read_subtasks(paca, story))['changed']
    return [key for key in open_task_keys if changed.get(key, {}).get('status') == TaskStatus.DONE]


def next_notice(cfg, record, paca):
    """The Notice for an open Story by its record, or None. Raises PacaError when the board cannot be read. There is
    one at a time: a stop, its end, an answer, a person's tasks. Each hides only those behind it, and only until the
    conductor has run its command."""
    if not board_on(cfg) or not record.get('story_id'):   # opened without a board
        return None
    key, asked, synced = record['story'], open_question(record), (record.get('links') or {}).get('at')
    try:
        story = read_story(cfg, record, paca)
        if is_set_back(cfg, record, story):
            return Notice(f'back {synced}', f'DEVLOOP BACK story={key}',
                          'A person set the status back. Run devloop story sync for this Story, which looks at the '
                          'board again and decides', True)      # the team goes on by it, as by an answer
        if asked and asked['person']:   # without a person it is the team's last word, and asks nobody
            question, answer = find_answer(cfg, record, paca)
            if answer:
                return Notice(f'answer {question}', f'DEVLOOP ANSWER story={key}',
                              f'{answer}\nRun devloop story resume for this Story, which looks at the board again and '
                              'decides', True)
        done = tasks_done_after_merge(cfg, record, paca, story)
    except StoryLost as lost:
        stopped = isinstance(lost, StoryStopped)
        if stopped and open_stories(cfg).get(key, {}).get('board_status') in (None, BoardStatus.REFINEMENT):
            return None     # the team gave the Story up after `record` was read: this is its own Refinement
        return Notice(f'stop {lost.how} {synced}', f'DEVLOOP STOP story={key} why={lost.how}',
                      'Do nothing more for this Story but run devloop story sync for it, which looks at the board '
                      f"again and records the {'stop' if stopped else 'end'}", False)
    return Notice(f"done {synced} {','.join(done)}", f'DEVLOOP TASK_DONE story={key}',
                  f"{', '.join(done)}\nRun devloop story sync for this Story, which looks at the board again and "
                  'decides', True) if done else None
