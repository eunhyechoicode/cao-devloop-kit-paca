"""Turns GitHub's auto-merge off while another command has the lock on the records. It turns nothing on and writes no
record: what it did is kept by shared/story/kept_turn_off.py until a command that has the lock takes it over.
Library only."""
import json
import time

from commands.gate.auto_merge import gh_pr
from commands.gate.conditions import story_is_closed, story_is_stopped
from shared.connections import LOCK_SECONDS, TURN_OFF_SECONDS, TURN_OFF_WITHOUT_RECORDS_SECONDS
from shared.story.kept_turn_off import keep_turn_off
from shared.story.records import RecordInUse, auto_merge_locked, read_record


def turn_off_without_records_lock(cfg, story_key, guard):
    """What --disarm does then, or with `guard` --guard. Gives back why nothing was done, or None when auto-merge was
    turned off."""
    deadline = time.monotonic() + TURN_OFF_WITHOUT_RECORDS_SECONDS
    try:
        with auto_merge_locked(cfg, LOCK_SECONDS):
            return turn_off_and_keep(cfg, story_key, guard, deadline)
    except RecordInUse:
        return 'another merge gate is at work'
    except SystemExit as failed:     # read_record() and gh_pr() end with the reason
        return str(failed)


def turn_off_and_keep(cfg, story_key, guard, deadline):
    """The caller has the lock on auto-merge: until it lets go no gate arms, and no other one turns off."""
    story = read_record(cfg, story_key)
    reasons = story_is_stopped(story) + story_is_closed(story) if guard else ['--disarm']
    if not reasons:
        return f'{story_key} is neither stopped nor ended'
    number = story.get('pr')
    if not number:
        return f'{story_key} has no pull request'
    pull_request = json.loads(gh_pr(cfg, f'view pr={number}', 'view', str(number), '--json',
                                    'autoMergeRequest,headRefOid,state',
                                    timeout_seconds=deadline - TURN_OFF_SECONDS - time.monotonic()))
    if pull_request['state'] != 'OPEN' or not pull_request['autoMergeRequest']:
        return f"auto-merge is not on: pr={number} state={pull_request['state']}"
    gh_pr(cfg, f'disarm pr={number}', 'merge', str(number), '--disable-auto',
          timeout_seconds=deadline - time.monotonic())
    # The head that the record has as armed, also after a new commit: by it the turn-off is taken over.
    head = (story.get('armed') or {}).get('head') or pull_request['headRefOid']
    keep_turn_off(cfg, story_key, head, f"record_in_use {' '.join(reasons)}")
    print(f"DISARMED pr={number} while the record was in use: {' '.join(reasons)}")
    return None
