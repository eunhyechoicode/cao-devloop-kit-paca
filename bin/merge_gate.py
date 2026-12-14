#!/usr/bin/env python3
"""May this Story's pull request be armed for auto-merge right now? Code decides, not a prompt.

  merge_gate.py --story KEY            fetch everything fresh, print one decision line
  merge_gate.py --story KEY --arm      on ARM, arm GitHub squash auto-merge pinned to the head
  merge_gate.py --story KEY --rearm    on STALLED, turn auto-merge off and on again, pinned to the head

Decisions (one line, exit code):
  ARM <head> lines=<n>             0   every condition holds
  DENY <reason>                    1   out of scope or paused; never act
  WAIT <reasons>                   3   in scope, not yet (checks running, approval missing, ...)
  HOLD <reasons>                   5   something must be fixed or read first
  ESCALATE_SIZE lines=<n> cap=<c>  6   otherwise ready; too big for an automatic merge
  STALLED <head> lines=<n>         7   already armed, GitHub reports it mergeable, yet it has not
                                       merged (GitHub re-checks auto-merge only on new events,
                                       e.g. not after an App permission change)

ARM needs all of these on the pull request's current head:
  - open, not a draft, base is the configured base branch, author is the owner login;
  - every AI task of the Story is done, and each one's last commit carries both task review
    statuses (review 1 by the task reviewer, review 2 by the Codex reviewer) as success; every
    person's task that is not marked after-merge is done;
  - the App's latest review is APPROVED on this exact head, and GitHub counts it (reviewDecision
    is not REVIEW_REQUIRED; an App needs Contents: write for its approval to count), and no
    CHANGES_REQUESTED review or owner comment came after the last commit (owner comments are
    human feedback: HOLD);
  - every required check (branch protection, or workplace checks) is present and green;
  - GitHub does not report a conflict, and the change is within max_changed_lines;
  - with doc_tasks enabled, the pull request adds the Story's task records
    (doc-tasks/<STORY>-<slug>/README.md and one page per sub-task; see story_doc.py).

Arming only turns on GitHub's own auto-merge (`gh pr merge --auto --squash --match-head-commit`):
GitHub does the merge once its own branch protection agrees. When GitHub already allows the merge
at that moment, gh merges at once instead of waiting; branch protection decides either way.
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from workplace import load  # noqa: E402

EXIT = {'ARM': 0, 'DENY': 1, 'WAIT': 3, 'HOLD': 5, 'ESCALATE_SIZE': 6, 'STALLED': 7}
GREEN = {'success', 'neutral', 'skipped'}


def ts(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')) if value else None


def required_contexts(branch, cfg):
    """Required check names from branch protection; workplace checks as the fallback."""
    prot = (branch or {}).get('protection') or {}
    contexts = (prot.get('required_status_checks') or {}).get('contexts') or []
    if contexts:
        return list(contexts)
    checks = cfg.get('checks', {})
    return [checks[k] for k in ('ci', 'codex', 'final') if checks.get(k)]


def check_states(check_runs, combined_status):
    """name -> 'success' | 'failure' | 'pending'; for check runs the newest run per name wins.
    GitHub's combined status already holds only the newest status per context."""
    states = {}
    for run in sorted(check_runs, key=lambda r: r.get('completed_at') or r.get('started_at') or ''):
        if run.get('status') != 'completed':
            states[run.get('name')] = 'pending'
        else:
            states[run.get('name')] = 'success' if run.get('conclusion') in GREEN else 'failure'
    for st in (combined_status or {}).get('statuses', []):
        state = st.get('state')
        states[st.get('context')] = 'success' if state == 'success' else ('pending' if state == 'pending' else 'failure')
    return states


def decide(cfg, story, pr, commits, reviews, comments, check_runs, combined_status, branch,
           task_statuses, bot_login, review_decision=None, files=None):
    """Pure decision. Inputs are GitHub's own JSON. Returns (decision, detail)."""
    owner = cfg['owner_login']
    base = cfg['base_branch']
    checks = cfg.get('checks', {})
    if cfg.get('paused'):
        return 'DENY', 'paused'
    if not pr:
        return 'DENY', 'no_pull_request'
    if pr.get('state') != 'open':
        return 'DENY', f"state={pr.get('state')}{' merged' if pr.get('merged') else ''}"
    if pr.get('draft'):
        return 'DENY', 'draft'
    if (pr.get('base') or {}).get('ref') != base:
        return 'DENY', f"base={(pr.get('base') or {}).get('ref')}"
    if (pr.get('user') or {}).get('login') != owner:
        return 'DENY', f"author={(pr.get('user') or {}).get('login')}"
    head = pr['head']['sha']

    hold, wait = [], []
    # 1. Every task reviewed twice, on its own last commit.
    for task in story.get('tasks', []):
        if task.get('owner') == 'human':
            # A person's sub-task: before the merge it must be done; after-merge ones wait.
            if not task.get('after_merge') and task.get('status') != 'done':
                hold.append(f"human_task_open:{task['key']}")
            continue
        if task.get('status') != 'done':
            hold.append(f"task_not_done:{task['key']}")
            continue
        got = task_statuses.get(task.get('head') or '', {})
        for ctx in (checks.get('task_review_1'), checks.get('task_review_2')):
            if ctx and got.get(ctx) != 'success':
                hold.append(f"task_review_missing:{task['key']}:{ctx}={got.get(ctx, 'none')}")
    if not story.get('tasks'):
        hold.append('story_has_no_tasks')

    # 1b. The Story's task records (doc_tasks) are part of the pull request.
    doc = cfg.get('doc_tasks') or {}
    if doc.get('enabled') and files is not None:
        from story_doc import doc_dir, folder_name
        folder = f'{doc_dir(cfg)}/{folder_name(story)}/'
        names = {f.get('filename') for f in files}
        need = ['README.md'] + [f"{t['key']}.md" for t in story.get('tasks', [])]
        missing = [n for n in need if folder + n not in names]
        if missing:
            hold.append(f"doc_tasks_missing:{folder}{','.join(missing)}")

    # 2. Feedback after the last commit.
    last_commit_at = None
    for c in commits:
        at = ts(((c.get('commit') or {}).get('committer') or {}).get('date'))
        if at and (last_commit_at is None or at > last_commit_at):
            last_commit_at = at
    for rv in reviews:
        at = ts(rv.get('submitted_at'))
        if rv.get('state') == 'CHANGES_REQUESTED' and rv.get('commit_id') == head:
            hold.append(f"changes_requested:review:{rv.get('id')}")
        login = (rv.get('user') or {}).get('login')
        if login == owner and at and last_commit_at and at > last_commit_at and (rv.get('body') or '').strip():
            hold.append(f"human_feedback:review:{rv.get('id')}")
    acked = set(str(x) for x in story.get('acked_comments', []))
    for cm in comments:
        login = (cm.get('user') or {}).get('login')
        at = ts(cm.get('created_at'))
        if login == owner and at and last_commit_at and at > last_commit_at and str(cm.get('id')) not in acked:
            hold.append(f"human_feedback:comment:{cm.get('id')}")

    # 3. The App's approval on this exact head.
    bot_reviews = [rv for rv in reviews if (rv.get('user') or {}).get('login') == bot_login
                   and rv.get('state') in ('APPROVED', 'CHANGES_REQUESTED')]
    bot_reviews.sort(key=lambda rv: rv.get('submitted_at') or '')
    latest = bot_reviews[-1] if bot_reviews else None
    if not latest or latest.get('state') != 'APPROVED' or latest.get('commit_id') != head:
        wait.append('approval_missing_on_head')
    elif review_decision == 'REVIEW_REQUIRED':
        # reviewDecision is null when no review is required. GitHub counts approvals only from
        # reviewers with write access: an App with Contents: read-only can approve, but its
        # approval does not count.
        hold.append('approval_not_counted')

    # 4. Required checks.
    states = check_states(check_runs, combined_status)
    for ctx in required_contexts(branch, cfg):
        state = states.get(ctx)
        if state == 'failure':
            hold.append(f'check_failed:{ctx}')
        elif state != 'success':
            wait.append(f"check_{state or 'missing'}:{ctx}")

    # 5. Mergeability and size.
    mstate = pr.get('mergeable_state')
    if pr.get('mergeable') is False or mstate == 'dirty':
        hold.append('conflict')
    elif pr.get('mergeable') is None:
        wait.append('mergeable_unknown')

    if hold:
        return 'HOLD', ' '.join(dict.fromkeys(hold))
    if wait:
        return 'WAIT', ' '.join(dict.fromkeys(wait))
    lines = int(pr.get('additions') or 0) + int(pr.get('deletions') or 0)
    cap = int(cfg.get('limits', {}).get('max_changed_lines') or 1500)
    if lines > cap:
        return 'ESCALATE_SIZE', f'lines={lines} cap={cap}'
    if pr.get('auto_merge'):
        # Armed and every condition holds. 'clean' means GitHub itself would merge now; if the
        # pull request is still open, auto-merge missed its moment (it re-checks only on events).
        if mstate == 'clean':
            return 'STALLED', f'{head} lines={lines}'
        return 'WAIT', 'already_armed'
    return 'ARM', f'{head} lines={lines}'


def fetch_and_decide(cfg, story_key):
    from gh_app import GitHubApp  # imported here so decide() stays importable without config
    from story import read_story
    story = read_story(cfg, story_key)
    gh = GitHubApp(cfg)
    if not story.get('pr'):
        return 'DENY', 'no_pull_request', None
    n = story['pr']
    pr = gh.get(f'pulls/{n}')
    head = pr['head']['sha']
    commits = gh.get(f'pulls/{n}/commits', paginate=True)
    reviews = gh.get(f'pulls/{n}/reviews', paginate=True)
    comments = gh.get(f'issues/{n}/comments', paginate=True)
    runs = gh.get(f'commits/{head}/check-runs?per_page=100').get('check_runs', [])
    combined = gh.get(f'commits/{head}/status')
    branch = gh.get(f"branches/{cfg['base_branch']}")
    task_statuses = {}
    for task in story.get('tasks', []):
        sha = task.get('head')
        if sha and sha not in task_statuses:
            st = gh.get(f'commits/{sha}/status')
            task_statuses[sha] = {s['context']: s['state'] for s in st.get('statuses', [])}
    owner, name = cfg['repo'].split('/', 1)
    gql = gh.graphql('query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n)'
                     '{pullRequest(number:$p){reviewDecision}}}', {'o': owner, 'n': name, 'p': n})
    review_decision = gql['repository']['pullRequest']['reviewDecision']
    files = gh.get(f'pulls/{n}/files?per_page=100', paginate=True)
    decision, detail = decide(cfg, story, pr, commits, reviews, comments, runs, combined, branch,
                              task_statuses, gh.bot_login, review_decision, files)
    return decision, detail, pr


def arm(cfg, pr_number, head):
    """Arm GitHub's auto-merge as the repository owner (gh), pinned to the checked head."""
    cmd = ['gh', 'pr', 'merge', str(pr_number), '-R', cfg['repo'], '--auto', '--squash',
           '--match-head-commit', head]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"FAILED arm pr={pr_number}: {(out.stderr or out.stdout).strip()[:300]}")
    view = subprocess.run(['gh', 'pr', 'view', str(pr_number), '-R', cfg['repo'], '--json',
                           'autoMergeRequest,headRefOid,state'], capture_output=True, text=True)
    info = json.loads(view.stdout or '{}')
    armed = bool(info.get('autoMergeRequest')) or info.get('state') == 'MERGED'
    print(f"ARMED pr={pr_number} head={head[:12]} state={info.get('state')} auto_merge={armed}")


def rearm(cfg, pr_number, head):
    """Turn auto-merge off and on again so GitHub evaluates it now."""
    out = subprocess.run(['gh', 'pr', 'merge', str(pr_number), '-R', cfg['repo'], '--disable-auto'],
                         capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"FAILED disarm pr={pr_number}: {(out.stderr or out.stdout).strip()[:300]}")
    arm(cfg, pr_number, head)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--story', required=True)
    ap.add_argument('--arm', action='store_true')
    ap.add_argument('--rearm', action='store_true')
    args = ap.parse_args()
    cfg = load()
    decision, detail, pr = fetch_and_decide(cfg, args.story)
    print(f'{decision} {detail}')
    if decision == 'ARM' and args.arm:
        if cfg.get('mode') == 'observe':
            print(f"WOULD arm pr={pr['number']} (mode=observe; ask the user)")
        else:
            arm(cfg, pr['number'], pr['head']['sha'])
    if decision == 'STALLED' and args.rearm:
        if cfg.get('mode') == 'observe':
            print(f"WOULD re-arm pr={pr['number']} (mode=observe; ask the user)")
        else:
            rearm(cfg, pr['number'], pr['head']['sha'])
    sys.exit(EXIT[decision])


if __name__ == '__main__':
    main()
