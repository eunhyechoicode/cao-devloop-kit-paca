"""Read-only GitHub poll for devloop-pr-watch: one snapshot per watched pull request, and a pure diff
that turns two snapshots into events. Never writes to GitHub.

Events (each names the PR and head):
  merged            the PR merged                       -> conductor finishes the Story
  closed            closed without merging              -> conductor tells the user
  conflict          GitHub now reports a merge conflict -> conductor makes a Bug for it
  check_failed      a check on the head newly failed    -> conductor treats it as review feedback
  head_moved        somebody pushed to an armed pull request -> conductor runs the merge gate, which
                    turns auto-merge off when the new commit was not reviewed
  human_feedback    the owner or an approver commented  -> conductor reads it (as data) and decides
  human_changes_requested
                    a person requested changes          -> conductor reads it and makes a Bug
  human_approved    an approver approved this head      -> conductor runs the merge gate again
  human_approval_withdrawn
                    that approval was dismissed or replaced -> conductor runs the merge gate, which
                    turns auto-merge off when the approval was needed
  approval_label    an approver set or removed the label that asks for a person's approval
                    -> conductor runs the merge gate
  ready_for_gate    approved by the App on this head, every required check green, not armed
                    -> conductor runs the merge gate. Again when a check ran once more on the same
                    head, when auto-merge was switched off, or when the gate has said WAIT since
  approval_not_counted
                    the App approved this head but GitHub does not count it (the App lacks write
                    access) -> conductor tells the user; a setup problem
  armed_not_merging auto-merge is on and GitHub has reported the PR mergeable for a whole interval,
                    yet it is still open -> conductor runs the merge gate with --rearm
"""
from shared.github.approvals import approved_by, feedback, latest_opinions, login_of, marked_for_approval, review_facts
from shared.github.checks import GREEN, CheckResult


def stalled(snap):
    """Armed, approved, every required check green and GitHub says mergeable: it should merge."""
    return bool(snap) and snap.get('state') == 'open' and bool(snap.get('auto_merge')) \
        and bool(snap.get('approved_on_head')) and snap.get('review_decision') != 'REVIEW_REQUIRED' \
        and snap.get('mergeable_state') == 'clean' \
        and all(snap.get('checks', {}).get(c) == CheckResult.SUCCESS for c in snap.get('required', []))


def snapshot(gh, number, cfg, bot_login, required):
    """What diff() compares. `required` holds the checks the merge gate waits for; the policy
    check is not among them, because the gate sets that one itself."""
    pr = gh.get(f'pulls/{number}')
    head = pr['head']['sha']
    reviews = gh.get(f'pulls/{number}/reviews', paginate=True)
    comments = gh.get(f'issues/{number}/comments', paginate=True)
    labels = gh.get(f'issues/{number}/events', paginate=True)
    runs = gh.get(f'commits/{head}/check-runs?per_page=100').get('check_runs', [])
    combined = gh.get(f'commits/{head}/status')
    checks = {}
    for run in sorted(runs, key=lambda r: r.get('completed_at') or r.get('started_at') or ''):
        checks[run['name']] = (CheckResult.PENDING if run.get('status') != 'completed'
                               else (CheckResult.SUCCESS if run.get('conclusion') in GREEN else CheckResult.FAILURE))
    for st in combined.get('statuses', []):
        commit_state = st.get('state')
        checks[st['context']] = (CheckResult.SUCCESS if commit_state == CheckResult.SUCCESS else
                                 CheckResult.PENDING if commit_state == CheckResult.PENDING else CheckResult.FAILURE)
    opinions = latest_opinions(reviews)
    bot = opinions.get(bot_login) or {}
    review_decision, app_counts = review_facts(gh, number, head)
    return {
        'number': number, 'title': pr.get('title'), 'head': head, 'state': pr.get('state'),
        'merged': bool(pr.get('merged')), 'mergeable_state': pr.get('mergeable_state'),
        'auto_merge': bool(pr.get('auto_merge')), 'checks': checks,
        'approved_on_head': bot.get('state') == 'APPROVED' and bot.get('commit_id') == head,
        'app_counts': app_counts, 'review_decision': review_decision,
        'owner_items': sorted(name for name, _ in feedback(cfg, reviews, comments)),
        'approved_by': approved_by(cfg, reviews, head), 'needs_approval': marked_for_approval(cfg, labels),
        'changes_requested': sorted(f"review:{rv['id']}" for rv in opinions.values()
                                    if rv['state'] == 'CHANGES_REQUESTED' and login_of(rv) != bot_login),
        'required': list(required), 'branch': pr['head'].get('ref'),
    }


def uncounted(snap):
    """GitHub still wants a review although the App approved this head, and not because branch
    protection asks for more people: the App's own approval does not count."""
    return bool(snap['approved_on_head']) and snap.get('review_decision') == 'REVIEW_REQUIRED' \
        and not snap.get('app_counts')


def diff(prev, cur):
    """Events between two snapshots of one PR. prev=None means first sight: only terminal
    states and readiness are reported, so a restart does not replay old history."""
    events = []
    n, head = cur['number'], cur['head'][:8]

    def ev(kind, detail=''):
        events.append({'pr': n, 'head': cur['head'], 'kind': kind, 'detail': detail})

    if cur['merged'] and not (prev or {}).get('merged'):
        ev('merged', f'pr#{n} merged')
        return events
    if cur['state'] == 'closed' and (prev or {}).get('state') != 'closed':
        ev('closed', f'pr#{n} closed without merge')
        return events
    if cur['state'] != 'open':
        return events
    if prev:
        if cur['mergeable_state'] == 'dirty' and prev.get('mergeable_state') != 'dirty':
            ev('conflict', f'pr#{n} head={head} conflicts with the base branch')
        same_head = prev.get('head') == cur['head']
        if not same_head and (prev.get('auto_merge') or cur['auto_merge']):
            ev('head_moved', f'pr#{n} head={head} is a new commit on an armed pull request')
        for name, check_result in sorted(cur['checks'].items()):
            before = prev.get('checks', {}).get(name) if same_head else None
            if check_result == CheckResult.FAILURE and before != CheckResult.FAILURE:
                ev('check_failed', f'pr#{n} head={head} check {name} failed')
        new_items = [x for x in cur['owner_items'] if x not in set(prev.get('owner_items', []))]
        if new_items:
            ev('human_feedback', f"pr#{n} new feedback from a person: {', '.join(new_items)}")
        asked = [x for x in cur.get('changes_requested', []) if x not in prev.get('changes_requested', [])]
        if asked:
            ev('human_changes_requested', f"pr#{n} head={head} a person requested changes: {', '.join(asked)}")
        had, has = set(prev.get('approved_by', [])), set(cur.get('approved_by', []))
        if same_head and (has - had or (prev.get('review_decision') == 'REVIEW_REQUIRED'
                                        and cur.get('review_decision') == 'APPROVED')):
            ev('human_approved', f'pr#{n} head={head} approved by a person')
        if same_head and had - has:
            ev('human_approval_withdrawn', f"pr#{n} head={head} no longer approved by {', '.join(sorted(had - has))}")
        if bool(cur.get('needs_approval')) != bool(prev.get('needs_approval')):
            ev('approval_label', f"pr#{n} head={head} a person's approval is "
                                 f"{'now' if cur.get('needs_approval') else 'no longer'} asked for")
    if uncounted(cur):
        if not prev or prev.get('uncounted_head') != cur['head']:
            ev('approval_not_counted', f'pr#{n} head={head} approved by the App but GitHub does not count it')
        cur['uncounted_head'] = cur['head']
    if stalled(cur) and stalled(prev or {}) and prev.get('head') == cur['head'] \
            and prev.get('stalled_head') != cur['head']:
        ev('armed_not_merging', f'pr#{n} head={head} armed and mergeable but not merged')
        cur['stalled_head'] = cur['head']
    elif prev and prev.get('stalled_head'):
        cur['stalled_head'] = prev['stalled_head']
    ready = (cur['approved_on_head'] and not uncounted(cur) and not cur['auto_merge']
             and all(cur['checks'].get(c) == CheckResult.SUCCESS for c in cur['required']))
    was_ready = bool(prev) and prev.get('ready_head') == cur['head']
    told = (prev or {}).get('gate_wait_told')
    if ready and (not was_ready or (cur.get('gate_wait') and cur['gate_wait'] != told)):
        ev('ready_for_gate', f'pr#{n} head={head} approved and all required checks green')
    cur['ready_head'] = cur['head'] if ready else None
    cur['gate_wait_told'] = cur.get('gate_wait') if ready else told
    return events
