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
import json
import subprocess
import sys
from datetime import datetime
from enum import StrEnum

from shared.github.approvals import (approved_by, approvers, feedback, has_label, latest_opinions,
                                     marked_for_approval)
from shared.github.checks import GREEN, CheckResult
from shared.story.flow import compare_links, compare_story, is_human
from shared.story.status import CLOSED, StopReason, StoryState, TaskStatus
from shared.settings import GateMode, board_on, load
from shared.settings_check import check_settings

LOCK_SECONDS = 10            # for the lock on the records
GH_TIMEOUT_SECONDS = 60      # for one command of gh


class Decision(StrEnum):
    """The gate's answer, the first word of its line. More on each is at the head of this file."""
    ARM = 'ARM'                         # auto-merge may be turned on
    DENY = 'DENY'                       # out of scope, or the kit is paused
    WAIT = 'WAIT'                       # in scope, but not yet, for example while a check runs
    HOLD = 'HOLD'                       # something must be fixed or read first
    ESCALATE_SIZE = 'ESCALATE_SIZE'     # too big, and nobody is named who could approve it
    STALLED = 'STALLED'                 # it is armed and GitHub could merge it, but has not
    WAIT_HUMAN_APPROVAL = 'WAIT_HUMAN_APPROVAL'


# Auto-merge must not stay on.
STOPS = (Decision.HOLD, Decision.WAIT_HUMAN_APPROVAL, Decision.ESCALATE_SIZE, Decision.DENY)
EXIT = {Decision.ARM: 0, Decision.DENY: 1, Decision.WAIT: 3, Decision.HOLD: 5, Decision.ESCALATE_SIZE: 6,
        Decision.STALLED: 7, Decision.WAIT_HUMAN_APPROVAL: 8}


def ts(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')) if value else None


def protected_contexts(branch):
    prot = (branch or {}).get('protection') or {}
    return list((prot.get('required_status_checks') or {}).get('contexts') or [])


def required_contexts(branch, cfg):
    """Check names that must be green before arming: what branch protection requires (workplace
    checks as the fallback) and always the kit's own two. The policy check is left out: this
    script sets it itself, after the rest is green."""
    checks = cfg.get('checks', {})
    names = protected_contexts(branch) or [checks[k] for k in ('ci',) if checks.get(k)]
    names += [checks[k] for k in ('codex', 'final') if checks.get(k)]
    return [n for n in dict.fromkeys(names) if n != checks.get('policy')]


def check_states(check_runs, combined_status):
    """name -> CheckResult; for check runs the newest run per name wins.
    GitHub's combined status already holds only the newest status per context."""
    states = {}
    for run in sorted(check_runs, key=lambda r: r.get('completed_at') or r.get('started_at') or ''):
        if run.get('status') != 'completed':
            states[run.get('name')] = CheckResult.PENDING
        else:
            states[run.get('name')] = CheckResult.SUCCESS if run.get('conclusion') in GREEN else CheckResult.FAILURE
    for st in (combined_status or {}).get('statuses', []):
        commit_state = st.get('state')
        states[st.get('context')] = (CheckResult.SUCCESS if commit_state == CheckResult.SUCCESS else
                                     CheckResult.PENDING if commit_state == CheckResult.PENDING else
                                     CheckResult.FAILURE)
    return states


def unreviewed_ranges(compare, base_branch, tasks, commits, head):
    """[(commit the range starts after, files changed in it)], newest first: the parts of the pull
    request that lie outside base..head of every done AI task. compare(a, b) returns the files
    changed from a to b and their common ancestor. Works back from the head, so a later task whose
    base reaches further back also covers what an earlier one left out."""
    place = {c.get('sha'): i for i, c in enumerate(commits)}
    done = [t for t in tasks if not is_human(t) and t.get('status') == TaskStatus.DONE
            and t.get('base') and t.get('head') in place]
    out, start = [], head
    for task in sorted(done, key=lambda t: place[t['head']], reverse=True):
        if place[task['head']] < place.get(start, -1):
            out.append((task['head'], compare(task['head'], start)[0]))
            start = task['head']
        if place.get(task['base'], -1) < place.get(start, -1):
            start = task['base']
    files, origin = compare(base_branch, start)   # nothing, when the first base is on the base branch
    return out + [(origin, files)]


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
           label_events=None, unreviewed=(), link_holds=()):
    """Pure decision. Inputs are GitHub's own JSON. Returns (decision, detail).

    app_counts    whether GitHub counts the App's approval of this head (None: not known)
    unreviewed    what unreviewed_ranges() found
    link_holds    what board_holds() found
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

    hold, wait = unknown_values(story) + list(link_holds), []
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

    # 4. Required checks.
    states = check_states(check_runs, combined_status)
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


def board_holds(cfg, story):
    """What keeps the Story and its direct subtasks, as Paca shows them now, from being what the record says.
    Whether a person's subtask for after the merge is done is not looked at. Nothing is written, to neither."""
    if not board_on(cfg):
        return []
    from shared.paca.api import PacaError
    from commands.story import StoryLost, read_links
    try:
        linked, shown = read_links(cfg, story)
    except StoryLost as lost:
        return [f"board:{lost.how.upper()}:{story['story']}"]
    except PacaError as exc:
        print(f'hint: {exc}', file=sys.stderr)
        return [f'board:NOT_READ:{exc.status}']
    found, (behind, _) = compare_links(cfg, story, linked), compare_story(cfg, story, shown)
    later = [t['key'] for t in story['tasks'] if t.get('after_merge')]
    return [f"board:{line.split(' ', 2)[0]}:{line.split(' ', 2)[1]}"
            for line in found['problems'] + ([behind] if behind else [])] \
        + [f"board:NEW:{item['key']}" for item in found['new']] + [f'board:LATE:{key}' for key in found['late']] \
        + [f'board:CHANGED:{key}' for key, change in found['changed'].items()
           if key not in later or 'owner' in change]


def story_pull(cfg, story_key):
    """The Story's pull request as GitHub shows it now, or None when it has none."""
    from shared.github.api import GitHubApp
    from commands.story import read_story
    n = read_story(cfg, story_key).get('pr')
    return GitHubApp(cfg).get(f'pulls/{n}') if n else None


def comparer(gh):
    """compare(a, b) for unreviewed_ranges()."""
    from shared.github.api import GitHubError

    def compare(a, b):
        try:
            got = gh.get(f'compare/{a}...{b}')
        except GitHubError as exc:
            if exc.status not in (404, 422):
                raise
            return [f'(GitHub cannot compare {a[:12]} with {b[:12]})'], a
        rows = got.get('files') or []
        files = [name for f in rows for name in (f.get('previous_filename'), f['filename']) if name]
        if len(rows) >= 300:   # GitHub lists no more than this
            files.append('(300 files or more)')
        return files, (got.get('merge_base_commit') or {}).get('sha') or a
    return compare


def fetch_and_decide(cfg, story_key):
    """(decision, detail, pull request, branch)."""
    from shared.github.approvals import review_facts
    from shared.github.api import GitHubApp  # imported here so decide() stays importable without config
    from commands.story import read_story
    story = read_story(cfg, story_key)
    errors, _ = check_settings(cfg, board_on(cfg))
    if errors:
        return Decision.DENY, f'configuration_error: {errors[0]}', story_pull(cfg, story_key), None
    gh = GitHubApp(cfg)
    if not story.get('pr'):
        return Decision.DENY, 'no_pull_request', None, None
    n = story['pr']
    pr = gh.get(f'pulls/{n}')
    if pr.get('state') != 'open':
        return (*decide(cfg, story, pr, [], [], [], [], {}, {}, {}, gh.bot_login), pr, None)
    head = pr['head']['sha']
    commits = gh.get(f'pulls/{n}/commits', paginate=True)
    reviews = gh.get(f'pulls/{n}/reviews', paginate=True)
    comments = gh.get(f'issues/{n}/comments', paginate=True)
    label_events = gh.get(f'issues/{n}/events', paginate=True)
    runs = gh.get(f'commits/{head}/check-runs?per_page=100').get('check_runs', [])
    combined = gh.get(f'commits/{head}/status')
    branch = gh.get(f"branches/{cfg['base_branch']}")
    task_statuses = {}
    for task in story.get('tasks', []):
        sha = task.get('head')
        if sha and sha not in task_statuses:
            st = gh.get(f'commits/{sha}/status')
            task_statuses[sha] = {s['context']: s['state'] for s in st.get('statuses', [])}
    unreviewed = unreviewed_ranges(comparer(gh), cfg['base_branch'], story.get('tasks', []), commits, head)
    review_decision, app_counts = review_facts(gh, n, head)
    files = gh.get(f'pulls/{n}/files?per_page=100', paginate=True)
    decision, detail = decide(cfg, story, pr, commits, reviews, comments, runs, combined, branch,
                              task_statuses, gh.bot_login, review_decision, files, app_counts,
                              label_events, unreviewed, board_holds(cfg, story))
    return decision, detail, pr, branch


def set_policy_check(cfg, branch, head, decision, detail):
    """Tell GitHub, on this exact head, whether the exception rules are met. Only when branch
    protection asks for it. A head without the check, or with a running one, does not merge."""
    name = cfg.get('checks', {}).get('policy')
    if not name or name not in protected_contexts(branch):
        return
    from shared.github.api import GitHubApp
    body = {'name': name, 'head_sha': head}
    if decision == Decision.ARM:
        body.update(status='completed', conclusion='success', output={
            'title': 'No open exception', 'summary': 'Within the size limit and not marked for approval, or '
                                                     'approved by a designated person on this commit.'})
    else:
        body.update(status='in_progress', output={
            'title': 'Waiting for a person to approve this commit',
            'summary': f"Reason: {detail.split(' ', 1)[-1]}. An approval counts only on this commit."})
    GitHubApp(cfg).post('/check-runs', body)
    print(f"POLICY {name}={body.get('conclusion', 'in_progress')} sha={head[:12]}")


def gh_pr(cfg, what, *args):
    try:     # `devloop story` waits while the gate runs
        out = subprocess.run(['gh', 'pr', *args, '-R', cfg['repo']], capture_output=True, text=True,
                             timeout=GH_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        sys.exit(f'FAILED {what}: gh gave no answer')
    if out.returncode != 0:
        sys.exit(f'FAILED {what}: {(out.stderr or out.stdout).strip()[:300]}')
    return out.stdout


def arm(cfg, story_key, pr_number, head):
    """Arm GitHub's auto-merge as the repository owner (gh), pinned to the checked head."""
    from commands.story import record_armed
    gh_pr(cfg, f'arm pr={pr_number}', 'merge', str(pr_number), '--auto', '--squash', '--match-head-commit', head)
    record_armed(cfg, story_key, head)
    info = json.loads(gh_pr(cfg, f'view pr={pr_number}', 'view', str(pr_number), '--json',
                            'autoMergeRequest,headRefOid,state') or '{}')
    armed = bool(info.get('autoMergeRequest')) or info.get('state') == 'MERGED'
    print(f"ARMED pr={pr_number} head={head[:12]} state={info.get('state')} auto_merge={armed}")


def disarm(cfg, story_key, pr_number, why=None):
    from commands.story import record_armed
    gh_pr(cfg, f'disarm pr={pr_number}', 'merge', str(pr_number), '--disable-auto')
    record_armed(cfg, story_key, None, why)
    print(f'DISARMED pr={pr_number}')


def turn_off(cfg, story_key, pr, why=None):
    """Switch auto-merge off if it is on, in every mode. When GitHub already shows it off although
    the gate had switched it on, the record learns that. True when something was switched off."""
    from commands.story import read_story, record_armed, record_switched_off
    if not pr or pr.get('merged'):
        # `devloop story merged` does not come for a Story that was given up.
        if why and pr and read_story(cfg, story_key)['state'] == StoryState.ABANDONED:
            record_armed(cfg, story_key, None, why)
        return False
    if pr.get('state') != 'open':
        record_armed(cfg, story_key, None)
    elif pr.get('auto_merge'):
        disarm(cfg, story_key, pr['number'], why)
        return True
    else:
        record_switched_off(cfg, story_key, pr['head']['sha'])
    return False


def note_wait(cfg, story_key, pr, decision, detail):
    """Nothing to do now. When auto-merge is on, the record says so too, also when this script died
    right after arming or a person switched it on. Unless only the merge itself is awaited,
    devloop-pr-watch has to wake the conductor again."""
    from commands.story import record_armed, record_gate_wait
    if pr.get('auto_merge'):
        record_armed(cfg, story_key, pr['head']['sha'])
    if decision == Decision.WAIT and detail != 'already_armed':
        record_gate_wait(cfg, story_key)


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
    from commands.story import RecordInUse, locked
    try:
        with locked(cfg, LOCK_SECONDS):
            act(cfg, args)
    except RecordInUse:
        print(f'{Decision.HOLD} record_in_use')
        print('hint: nothing was done, auto-merge is as it was: run this command again', file=sys.stderr)
        sys.exit(EXIT[Decision.HOLD])


def act(cfg, args):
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
    acting = args.arm or args.rearm
    if (args.arm and decision == Decision.ARM) or (acting and decision == Decision.WAIT_HUMAN_APPROVAL):
        set_policy_check(cfg, branch, pr['head']['sha'], decision, detail)
    if acting and decision in STOPS:
        turn_off(cfg, args.story, pr)
    elif (args.arm and decision == Decision.ARM) or (args.rearm and decision == Decision.STALLED):
        if cfg.get('mode') == GateMode.OBSERVE:
            print(f"WOULD {'arm' if args.arm else 're-arm'} pr={pr['number']} (mode=observe; ask the user)")
        else:
            if args.rearm:
                disarm(cfg, args.story, pr['number'])
            arm(cfg, args.story, pr['number'], pr['head']['sha'])
    elif acting and decision in (Decision.WAIT, Decision.STALLED):
        note_wait(cfg, args.story, pr, decision, detail)
    sys.exit(EXIT[decision])
