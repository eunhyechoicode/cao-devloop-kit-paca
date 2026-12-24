"""What the conductor has to hear about a Story that it works on: that a person answered its question, or that a
person took the Story away. Library only.

notice() reads the board and writes nothing. What an answer and a stop are is story.py's own rule (find_answer()
and the_story()): the conductor runs story.py, which looks again and decides, so a notice that turns out wrong costs
one command. An answer is a comment by somebody whom Paca lists as a human member of the project now. The author is
the one in Paca's list of comments; what a webhook says of who acted plays no part. Of a comment only the id is told.

Assumed, because the trial did not show it:
- A Story that was deleted is answered with TASK_NOT_FOUND (14 in bin/paca_api.py). The receiver does not use the
  plugin's event task.deleted, so such a stop is told after the next hint or at the interval.
- Paca sends an event when a person is added to or taken off a Story, or comments on it. If it does not, or if the
  event gets lost, the interval finds the answer.
"""
import os
import sys
from collections import namedtuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
from story import StoryLost, asking, find_answer, the_story  # noqa: E402

# `about` tells two notices of one Story apart. `first` is the first line of the message and `rest` what follows the
# claim. `waits`: it is not told while the kit is paused.
Notice = namedtuple('Notice', 'about first rest waits')


def notice(cfg, data, paca):
    """The Notice for an open Story by its record, or None. Raises PacaError when the board cannot be read."""
    key, asked = data['story'], asking(data)
    try:
        if not asked or not asked['person']:   # without a person it is the team's last word, and asks nobody
            the_story(cfg, data, paca)
            return None
        question, answer = find_answer(cfg, data, paca)
    except StoryLost as lost:
        return Notice(f'stop {lost.how}', f'DEVLOOP STOP story={key} why={lost.how}',
                      'Do nothing more for this Story but run story.py sync for it, which looks at the board again and '
                      'records the end', False)
    return answer and Notice(f'answer {question}', f'DEVLOOP ANSWER story={key}',
                             f'{answer}\nRun story.py resume for this Story, which looks at the board again and '
                             'decides', True)
