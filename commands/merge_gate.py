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

No `devloop story` command works on the record while the gate does. When one has it for longer than LOCK_SECONDS, the
gate says HOLD record_in_use and exits 5: nothing was done, also not by --disarm, and auto-merge is as it was.
Run the command again.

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
from datetime import datetime

from commands.gate.auto_merge import STOPS, follow_decision, turn_off
from commands.gate.facts import fetch_facts, story_pull
from shared.github.approvals import (approved_by, approvers, feedback, has_label, latest_opinions,
                                     marked_for_approval)
from shared.github.checks import CheckResult, newest_check_results, protected_contexts, required_contexts
from shared.github.merge_decision import EXIT_CODES, Decision
from shared.settings import board_on, load
from shared.settings_check import check_settings
from shared.story.flow import is_human
from shared.story.records import RecordInUse, read_record, records_locked
from shared.story.status import CLOSED, StopReason, StoryState, TaskStatus

LOCK_SECONDS = 10            # for the lock on the records


def ts(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')) if value else None


def unknown_values(story):
    """The state, the reason for the stop and the statuses of the tasks that are in none of the enums: nothing can be
    decided by such a value. A value that is not there is no unknown one."""
    stop = story.get('blocked') or {}
    values = [('state', story.get('state'), StoryState), ('reason', stop.get('reason'), StopReason)]
    values += [(f"status:{task['key']}", task.get('status'), TaskStatus) for task in story.get('tasks', [])]
    return [f"unknown_{field}:{value}:allowed={','.join(enum)}" for field, value, enum in values
            if value is not None and value not in enum]


def decide(cfg, story, pr, commits, reviews, comments, check_runs, combined_status, branch,
           task_statuses, bot_login, review_decision=None, files=None, app_counts=None,
           label_events=None, unreviewed=(), board_differences=()):
    """Pure decision. Inputs are GitHub's own JSON. Returns (decision, detail).

    app_counts    whether GitHub counts the App's approval of this head (None: not known)
    unreviewed    what unreviewed_ranges() found
    board_differences  what the function of that name in commands/gate/facts.py found
    """
    owner = cfg['owner_login']
    base = cfg['base_branch']
    checks = cfg.get('checks', {})
    if cfg.get('paused'):
        return Decision.DENY, 'paused'
    if not pr:
        return Decision.DENY, 'no_pull_request'
    if pr.get('state') != 'open':
        return Decision.DENY, f"state={pr.get('state')}{' merged' if pr.get('merged') else ''}"
    if pr.get('draft'):
        return Decision.DENY, 'draft'
    if (pr.get('base') or {}).get('ref') != base:
        return Decision.DENY, f"base={(pr.get('base') or {}).get('ref')}"
    if (pr.get('user') or {}).get('login') != owner:
        return Decision.DENY, f"author={(pr.get('user') or {}).get('login')}"
    if story.get('state') in CLOSED:
        return Decision.DENY, 'story_closed'
    head, armed = pr['head']['sha'], bool(pr.get('auto_merge'))

    hold, wait = unknown_values(story) + list(board_differences), []
    if not armed and head in [(story.get(k) or {}).get('head') for k in ('armed', 'auto_merge_off')]:
        hold.append('auto_merge_turned_off')
    blocked = (story.get('blocked') or {}).get('reason')
    if blocked and blocked != StopReason.HUMAN_APPROVAL:
        hold.append(f'story_blocked:{blocked}')

    # 1. Every task reviewed on its own last commit, and that commit is what merges. The review may
    # have failed on it: the filter weighed its blockers and passed.
    shas = {c.get('sha') for c in commits}
    for task in story.get('tasks', []):
        if is_human(task):
            # A person's task: before the merge it must be done; after-merge ones wait.
            if not task.get('after_merge') and task.get('status') != TaskStatus.DONE:
                hold.append(f"human_task_open:{task['key']}")
            continue
        if task.get('status') != TaskStatus.DONE:
            hold.append(f"task_not_done:{task['key']}")
            continue
        if task.get('head') not in shas:
            hold.append(f"task_commit_not_in_pr:{task['key']}")
        check_results = task_statuses.get(task.get('head') or '', {})
        review, gate = checks['task_review'], checks['task_filter']
        if check_results.get(review) not in (CheckResult.SUCCESS, CheckResult.FAILURE):
            hold.append(f"task_review_missing:{task['key']}:{review}={check_results.get(review, 'none')}")
        if check_results.get(gate) != CheckResult.SUCCESS:
            hold.append(f"task_review_missing:{task['key']}:{gate}={check_results.get(gate, 'none')}")
    if not story.get('tasks'):
        hold.append('story_has_no_tasks')

    # 1b. The Story's task records (doc_tasks) are part of the pull request, and are the only
    # thing that changed outside the reviewed commits.
    doc = cfg.get('doc_tasks') or {}
    records = ''
    if doc.get('enabled'):
        from commands.story_doc import doc_dir, folder_name
        records = doc_dir(cfg) + '/'
        if files is not None:
            folder = f'{records}{folder_name(story)}/'
            names = {f.get('filename') for f in files}
            need = ['README.md'] + [f"{t['key']}.md" for t in story.get('tasks', [])]
            missing = [n for n in need if folder + n not in names]
            if missing:
                hold.append(f"doc_tasks_missing:{folder}{','.join(missing)}")
    slipped, since = [], None
    for start, changed in unreviewed:
        found = [f for f in changed if not (records and f.startswith(records))]
        if found:
            slipped, since = found + slipped, start
    if slipped:
        slipped = list(dict.fromkeys(slipped))
        hold.append('unreviewed_changes:' + ','.join(slipped[:5]) + (',...' if len(slipped) > 5 else '')
                    + f':since={since}')

    # 2. What people said.
    last_commit_at = None
    for c in commits:
        at = ts(((c.get('commit') or {}).get('committer') or {}).get('date'))
        if at and (last_commit_at is None or at > last_commit_at):
            last_commit_at = at
    acked = set(str(x) for x in story.get('acked_comments', []))
    for name, stamp in feedback(cfg, reviews, comments):
        if name.split(':', 1)[1] not in acked and ts(stamp) and last_commit_at and ts(stamp) > last_commit_at:
            hold.append(f'human_feedback:{name}')
    opinions, allowed = latest_opinions(reviews), approvers(cfg)
    asked = [rv for login, rv in opinions.items() if rv['state'] == 'CHANGES_REQUESTED'
             and (rv.get('commit_id') == head or login.lower() in allowed)]
    hold += [f"changes_requested:review:{rv.get('id')}" for rv in asked]
    bot = opinions.get(bot_login) or {}
    if review_decision == 'CHANGES_REQUESTED' and not asked and bot.get('state') != 'CHANGES_REQUESTED':
        hold.append('changes_requested:github')

    # 3. The App's approval on this exact head.
    by_protection = False
    if bot.get('state') != 'APPROVED' or bot.get('commit_id') != head:
        wait.append('approval_missing_on_head')
    elif review_decision == 'REVIEW_REQUIRED':
        # reviewDecision is null when no review is required. Either GitHub does not count the App
        # (it lacks Contents: write), or it does and branch protection wants someone else as well.
        by_protection = bool(app_counts)
        if not app_counts:
            hold.append('approval_not_counted')

    # 4. Required checks. One without a name gets None for it. The runs first: a commit status counts before a run.
    states = newest_check_results([dict(run, name=run.get('name')) for run in check_runs], {})
    named = (dict(status, context=status.get('context')) for status in (combined_status or {}).get('statuses', []))
    states |= newest_check_results([], {'statuses': named})
    for ctx in required_contexts(branch, cfg):
        check_result = states.get(ctx)
        if check_result == CheckResult.FAILURE:
            hold.append(f'check_failed:{ctx}')
        elif check_result != CheckResult.SUCCESS:
            wait.append(f"check_{check_result or 'missing'}:{ctx}")

    # 5. Mergeability.
    mstate = pr.get('mergeable_state')
    if pr.get('mergeable') is False or mstate == 'dirty':
        hold.append('conflict')
    elif pr.get('mergeable') is None:
        wait.append('mergeable_unknown')

    # 6. The exceptions that need a person.
    lines = int(pr.get('additions') or 0) + int(pr.get('deletions') or 0)
    cap = cfg['limits']['max_changed_lines']
    reasons = [f'size:lines={lines},cap={cap}'] if lines > cap else []
    if marked_for_approval(cfg, label_events):
        reasons.append('label')
    elif has_label(cfg, pr) and not allowed:
        hold.append('approval_label_without_approvers')
    if reasons and allowed and checks.get('policy') not in protected_contexts(branch):
        hold.append(f"policy_check_not_required:{checks.get('policy')}")

    needs_person = bool(reasons) and not approved_by(cfg, reviews, head)
    if hold:
        return Decision.HOLD, ' '.join(dict.fromkeys(hold))
    if wait and not (armed and needs_person):   # armed, it would merge as soon as the wait is over
        return Decision.WAIT, ' '.join(dict.fromkeys(wait))
    if needs_person and not allowed:
        return Decision.ESCALATE_SIZE, f'lines={lines} cap={cap}'
    if needs_person:
        return Decision.WAIT_HUMAN_APPROVAL, f"{head} {' '.join(reasons)}"
    if by_protection:
        return Decision.WAIT_HUMAN_APPROVAL, f'{head} branch_protection'
    if armed:
        # Armed and every condition holds. 'clean' means GitHub itself would merge now; if the
        # pull request is still open, auto-merge missed its moment (it re-checks only on events).
        if mstate == 'clean':
            return Decision.STALLED, f'{head} lines={lines}'
        return Decision.WAIT, 'already_armed'
    return Decision.ARM, f'{head} lines={lines}'


def fetch_and_decide(cfg, story_key):
    """(decision, detail, pull request, branch)."""
    from shared.github.api import GitHubApp  # imported here so decide() stays importable without config
    story = read_record(cfg, story_key)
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
    try:
        with records_locked(cfg, LOCK_SECONDS):
            carry_out(cfg, args)
    except RecordInUse:
        print(f'{Decision.HOLD} record_in_use')
        print('hint: nothing was done, auto-merge is as it was: run this command again', file=sys.stderr)
        sys.exit(EXIT_CODES[Decision.HOLD])


def carry_out(cfg, args):
    """Decide and do what the decision asks for. The caller has the lock on the record."""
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
