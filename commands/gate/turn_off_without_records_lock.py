"""Turns GitHub's auto-merge off while another command has the lock on the records. It turns nothing on and writes no
record: what it did is kept by shared/story/kept_turn_off.py until a command that has the lock takes it over.
Library only."""
import json
import sys
import time

from commands.gate.auto_merge import gh_pr
from commands.gate.conditions import story_is_closed, story_is_stopped
from shared.connections import LOCK_SECONDS, TURN_OFF_SECONDS
from shared.github.merge_decision import AUTO_MERGE_IS_NOT_ON
from shared.story.kept_turn_off import keep_turn_off
from shared.story.records import RecordInUse, auto_merge_locked, read_record


def turn_off_without_records_lock(cfg, story_key, guard, deadline):
    """What --disarm does then, or with `guard` --guard. `deadline` is a time of time.monotonic(). Gives back why
    nothing was done, or None when auto-merge was turned off."""
    before_turn_off_seconds = deadline - TURN_OFF_SECONDS - time.monotonic()     # little after a wait that ended late
    try:
        # Until this one lets go no gate arms, and no other one turns off.
        with auto_merge_locked(cfg, min(LOCK_SECONDS, before_turn_off_seconds)):
            try:
                number, head, reasons = turn_off_on_github(cfg, story_key, guard, deadline)
            except (SystemExit, OSError) as nothing_done:
                return str(nothing_done)
            keep_turn_off(cfg, story_key, head, f'record_in_use {reasons}')     # an error here is no "nothing done"
    except RecordInUse:
        return 'another merge gate is at work'
    print(f'DISARMED pr={number} while the record was in use: {reasons}')
    return None


def turn_off_on_github(cfg, story_key, guard, deadline):
    """(number of the pull request, the head, for what). Ends with the reason when there is nothing to turn off, as
    read_record() and gh_pr() do when they fail."""
    story = read_record(cfg, story_key)
    reasons = story_is_stopped(story) + story_is_closed(story) if guard else ['--disarm']
    if not reasons:
        sys.exit(f'{story_key} is neither stopped nor ended')
    number = story.get('pr')
    if not number:
        sys.exit(f'{story_key} has no pull request')
    pull_request = json.loads(gh_pr(cfg, f'view pr={number}', 'view', str(number), '--json',
                                    'autoMergeRequest,headRefOid,state',
                                    timeout_seconds=deadline - TURN_OFF_SECONDS - time.monotonic()))
    if pull_request['state'] != 'OPEN' or not pull_request['autoMergeRequest']:
        sys.exit(f"{AUTO_MERGE_IS_NOT_ON}: pr={number} state={pull_request['state']}")
    gh_pr(cfg, f'disarm pr={number}', 'merge', str(number), '--disable-auto',
          timeout_seconds=deadline - time.monotonic())
    # The head that the record has as armed, also after a new commit: by it the turn-off is taken over.
    head = (story.get('armed') or {}).get('head') or pull_request['headRefOid']
    return number, head, ' '.join(reasons)
