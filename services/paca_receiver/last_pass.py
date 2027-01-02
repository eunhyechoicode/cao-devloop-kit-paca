"""What the last pass over the board found, for a program that did not read the board itself: last_pass.json in
state/devloop-paca-receiver/. Library only.

handover.py collects it in a PassFindings and writes it once in each pass, also in a failed or a paused one:

  at                         the time of the pass, at its end
  paused                     whether the kit was paused when the pass began. Such a pass does not choose a Story
  board_was_read             whether this pass learned which Stories wait. If not, startable_story is what an earlier
                             pass knew, and stories_that_need_person is empty
  startable_story            the {"key", "since"} of the Story that could start, or null; also when it was not handed
                             over, because the conductor does not run or a clearing waits. `since` is the time of the
                             first pass that found it, and begins anew after another Story, after none and after a pause
  stories_that_need_person   {"key", "reason"} of each Story that does not start before a person acts
  problem                    why the pass failed, or "". With board_was_read a later step failed, such as an alert or
                             the message for the conductor; without it the pass did not get as far as the board's answer
"""
import re
from datetime import datetime

from shared.clock import time_text, utcnow
from shared.settings import dotted

FILE = 'last_pass.json'


class PassFindings:
    """What a pass has found so far."""

    def __init__(self, paused):
        self.paused = paused
        self.choice = None      # the Choice of choose_next_story(), once the board was read
        self.problem = ''


def write_last_pass(store, findings):
    at, choice = time_text(utcnow()), findings.choice
    skipped_stories = choice.skipped_stories if choice else []
    store.write(FILE, {
        'at': at, 'paused': findings.paused, 'board_was_read': choice is not None,
        'startable_story': find_startable_story(findings, read_startable_story(store), at),
        'stories_that_need_person': [{'key': skipped.key, 'reason': skipped.reason} for skipped in skipped_stories
                                     if skipped.needs_person],
        'problem': findings.problem})


def find_startable_story(findings, known_before, at):
    """{'key', 'since'} or None. `known_before` is the one of the pass before."""
    if findings.paused:
        return None
    if not findings.choice:
        return known_before
    if not findings.choice.story:
        return None
    key = findings.choice.story['key']
    return known_before if known_before and known_before['key'] == key else {'key': key, 'since': at}


def read_startable_story(store):
    """The startable_story of the pass before. None also when the file is missing or broken."""
    last_pass = store.read(FILE, None)
    key, since = dotted(last_pass, 'startable_story.key'), dotted(last_pass, 'startable_story.since')
    try:
        time = datetime.strptime(since, '%Y-%m-%dT%H:%M:%SZ')
    except (TypeError, ValueError):
        return None
    if time_text(time) != since:    # strptime also takes a time with a missing digit
        return None
    if not isinstance(key, str) or not re.fullmatch(r'[A-Z0-9]{1,10}-[1-9][0-9]{0,8}', key):
        return None
    return {'key': key, 'since': since}
