#!/usr/bin/env python3
"""May this Story's pull request be armed for auto-merge right now? Code decides, not a prompt.

  devloop merge_gate --story KEY       fetch everything fresh, print one decision line
  devloop merge_gate --story KEY --arm
                                       on ARM, arm GitHub squash auto-merge pinned to the head; on HOLD,
                                       WAIT_HUMAN_APPROVAL, ESCALATE_SIZE or DENY, turn it off if it was on
  devloop merge_gate --story KEY --rearm
                                       on STALLED, turn auto-merge off and on again, pinned to the head;
                                       off, as with --arm, when a condition no longer holds
  devloop merge_gate --story KEY --disarm
                                       turn auto-merge off and decide nothing (the Story stops, or new
                                       commits go to an armed pull request)
  devloop merge_gate --story KEY --guard
                                       for devloop-pr-watch: turn auto-merge off as with --arm, record why, and do
                                       nothing else. Exits 0 once it has looked, whatever it decided

No `devloop story` command works on the record while the gate does, and no two gates change auto-merge at once. The gate
waits for the lock on the records for LOCK_SECONDS at most, and with a flag then as long for the one on auto-merge.

Without the lock on the records --disarm turns auto-merge off all the same, and so does --guard when the record, as it
is saved then, says that the Story is stopped or has ended. The gate says DISARMED ... while the record was in use, and
exits 0. It writes no record: what it did is kept, and the next gate with a flag, or the next `devloop story` command
that changes the record, takes it over. In every other case the gate says HOLD record_in_use and exits 5: nothing was
done, and auto-merge is as it was. Run the command again.

Decisions (one line, exit code):
  ARM <head> lines=<n>             0   every condition holds
  DENY <reason>                    1   out of scope or paused; never act, and no approval changes it
  WAIT <reasons>                   3   in scope, not yet (checks running, approval missing, ...)
  HOLD <reasons>                   5   something must be fixed or read first
  ESCALATE_SIZE lines=<n> cap=<c>  6   otherwise ready, too big to merge alone, and merge_policy.approvers
                                       names nobody who could release it
  STALLED <head> lines=<n>         7   already armed, GitHub reports it mergeable, yet it has not
                                       merged (GitHub re-checks auto-merge only on new events,
                                       e.g. not after an App permission change)
  WAIT_HUMAN_APPROVAL <reasons>    8   otherwise ready, and one of the exceptions below needs a
                                       person's approval of this head

ARM needs all of these on the pull request's current head:
  - open, not a draft, base is the configured base branch, author is the owner login, and its Story
    was not given up;
  - the Story's record has no state, status or reason for a stop that the kit does not know (else
    HOLD unknown_<field>:<value>:allowed=<values>);
  - every AI task of the Story is done, its last commit is in the pull request and carries the task
    review statuses: the review (checks.task_review) set, and the filter (checks.task_filter, the
    last word on the review's blockers) as success. Every person's task that is not marked
    after-merge is done;
  - every change in the pull request outside the task records lies between the base and the head of
    a reviewed task: nothing slipped in before, between or after them;
  - nobody switched auto-merge off on this head since the gate armed it (only the user's word,
    given to a Story stopped for HUMAN_DECISION, starts it again);
  - the board, read now, agrees with the Story's record (else HOLD board:<what>:<key>): the Story has the
    status of the record and the conductor among its assignees, its direct subtasks are the ones in the
    record, and those of the team are Done. When Paca cannot be read: HOLD board:NOT_READ:<status>;
  - the App's latest review is APPROVED on this exact head, and GitHub counts it (an App needs
    Contents: write for that); no reviewer's change request stands, and no comment by the owner or
    an approver came after the last commit (people's feedback: HOLD until acknowledged);
  - every required check (branch protection, or workplace checks) is present and green;
  - GitHub does not report a conflict;
  - with doc_tasks enabled, the pull request adds the Story's task records
    (doc-tasks/<STORY>-<slug>/README.md and one page per task; see commands/story_doc.py).

Exceptions: more than max_changed_lines, or an approver set the label human-approval. Then a
person in merge_policy.approvers has to approve this exact head on GitHub; a new commit or a
dismissed approval means waiting again, also while a check still runs: an armed pull request is
disarmed at once. The approval lifts only the exception, never a condition above. Such a pull request is armed only when branch protection also requires the check
`devloop/merge-policy`, which this script sets per head: without it GitHub could merge a later
head nobody approved.

Arming only turns on GitHub's own auto-merge (`gh pr merge --auto --squash --match-head-commit`):
GitHub does the merge once its own branch protection agrees. When GitHub already allows the merge
at that moment, gh merges at once instead of waiting; branch protection decides either way.
"""
import argparse
import sys
import time

from commands.gate.auto_merge import STOPS, follow_decision, turn_off
from commands.gate.decision import decide
from commands.gate.facts import fetch_facts, story_pull
from commands.gate.turn_off_without_records_lock import turn_off_without_records_lock
from shared.connections import LOCK_SECONDS, TURN_OFF_WITHOUT_RECORDS_SECONDS
from shared.github.merge_decision import EXIT_CODES, Decision
from shared.settings import board_on, load
from shared.settings_check import check_settings
from shared.story.kept_turn_off import put_turn_off_into, read_kept_turn_off, take_over_kept_turn_off
from shared.story.records import RecordInUse, auto_merge_locked, read_record, records_locked


def fetch_and_decide(cfg, story_key):
    """(decision, detail, pull request, branch)."""
    from shared.github.api import GitHubApp
    story = read_record(cfg, story_key)
    put_turn_off_into(story, read_kept_turn_off(cfg, story_key))     # there is one only without a flag
    errors, _ = check_settings(cfg, board_on(cfg))
    if errors:
        return Decision.DENY, f'configuration_error: {errors[0]}', story_pull(cfg, story_key), None
    gh = GitHubApp(cfg)
    if not story.get('pr'):
        return Decision.DENY, 'no_pull_request', None, None
    facts = fetch_facts(cfg, gh, story)
    return (*decide(cfg, story, **facts), facts['pr'], facts['branch'])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--story', required=True)
    how = ap.add_mutually_exclusive_group()
    how.add_argument('--arm', action='store_true')
    how.add_argument('--rearm', action='store_true')
    how.add_argument('--disarm', action='store_true')
    how.add_argument('--guard', action='store_true')
    args = ap.parse_args()
    cfg = load()
    deadline = time.monotonic() + TURN_OFF_WITHOUT_RECORDS_SECONDS     # it counts the wait for the records too
    try:
        with records_locked(cfg, LOCK_SECONDS):
            if args.arm or args.rearm or args.disarm or args.guard:
                carry_out_with_auto_merge_locked(cfg, args)
            else:
                carry_out(cfg, args)
    except RecordInUse:
        if not (args.disarm or args.guard):
            hold_record_in_use()
        why_not = turn_off_without_records_lock(cfg, args.story, args.guard, deadline)
        if why_not is None:
            sys.exit(0)
        hold_record_in_use(why_not)


def hold_record_in_use(why_not=None):
    """`why_not` is why auto-merge was not turned off without the lock on the records."""
    print(f'{Decision.HOLD} record_in_use')
    if why_not:
        print(why_not)
    print('hint: nothing was done, auto-merge is as it was: run this command again', file=sys.stderr)
    sys.exit(EXIT_CODES[Decision.HOLD])


def carry_out_with_auto_merge_locked(cfg, args):
    """To the end: nobody turns auto-merge off after the decision."""
    try:
        with auto_merge_locked(cfg, LOCK_SECONDS):
            take_over_kept_turn_off(cfg, args.story)
            carry_out(cfg, args)
    except RecordInUse:
        hold_record_in_use()     # a gate without the lock on the records turns auto-merge off just now


def carry_out(cfg, args):
    """Decide and do what the decision asks for. The caller has the lock on the record, and with a flag also the one on
    auto-merge."""
    if args.disarm:
        pr = story_pull(cfg, args.story)
        if not turn_off(cfg, args.story, pr):
            print('MERGED already: run devloop story merged' if pr and pr.get('merged') else 'NOT_ARMED')
        sys.exit(0)
    decision, detail, pr, branch = fetch_and_decide(cfg, args.story)
    print(f'{decision} {detail}')
    if args.guard:
        if decision in STOPS:
            turn_off(cfg, args.story, pr, f'{decision} {detail}')
        sys.exit(0)
    if args.arm or args.rearm:
        follow_decision(cfg, args.story, pr, branch, decision, detail, args.rearm)
    sys.exit(EXIT_CODES[decision])
