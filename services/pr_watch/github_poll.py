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
  review_decision_approved
                    GitHub asked for a review and now reports the pull request as approved, without a
                    new approver                        -> conductor runs the merge gate again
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
from shared.github.checks import CheckResult, newest_check_results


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
    checks = newest_check_results(runs, combined)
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


def event(cur, kind, what):
    return {'pr': cur['number'], 'head': cur['head'], 'kind': kind, 'detail': f"pr#{cur['number']} {what}"}


def event_on_head(cur, kind, what):
    """An event whose line names the head too."""
    return event(cur, kind, f"head={cur['head'][:8]} {what}")


def has_new_approver(prev, cur):
    return bool(set(cur.get('approved_by', [])) - set(prev.get('approved_by', [])))


def review_decision_became_approved(prev, cur):
    return prev.get('review_decision') == 'REVIEW_REQUIRED' and cur.get('review_decision') == 'APPROVED'


def find_approval(prev, cur):
    """The new approval of a head that both snapshots have. GitHub's decision can change without a new approver, and
    GitHub does not say why."""
    if has_new_approver(prev, cur):
        return [event_on_head(cur, 'human_approved', 'approved by a person')]
    if not review_decision_became_approved(prev, cur):
        return []
    counts_app = ", and counts the App's approval" if cur.get('app_counts') else ''
    return [event_on_head(cur, 'review_decision_approved', f'GitHub reports it as approved{counts_app}')]


def find_changes(prev, cur):
    """What is new in an open pull request since the last snapshot."""
    events, same_head = [], prev.get('head') == cur['head']
    if cur['mergeable_state'] == 'dirty' and prev.get('mergeable_state') != 'dirty':
        events.append(event_on_head(cur, 'conflict', 'conflicts with the base branch'))
    if not same_head and (prev.get('auto_merge') or cur['auto_merge']):
        events.append(event_on_head(cur, 'head_moved', 'is a new commit on an armed pull request'))
    for name, check_result in sorted(cur['checks'].items()):
        before = prev.get('checks', {}).get(name) if same_head else None
        if check_result == CheckResult.FAILURE and before != CheckResult.FAILURE:
            events.append(event_on_head(cur, 'check_failed', f'check {name} failed'))
    new_items = [x for x in cur['owner_items'] if x not in set(prev.get('owner_items', []))]
    if new_items:
        events.append(event(cur, 'human_feedback', f"new feedback from a person: {', '.join(new_items)}"))
    asked = [x for x in cur.get('changes_requested', []) if x not in prev.get('changes_requested', [])]
    if asked:
        events.append(event_on_head(cur, 'human_changes_requested', f"a person requested changes: {', '.join(asked)}"))
    if same_head:
        events.extend(find_approval(prev, cur))
    withdrawn = sorted(set(prev.get('approved_by', [])) - set(cur.get('approved_by', [])))
    if same_head and withdrawn:
        events.append(event_on_head(cur, 'human_approval_withdrawn', f"no longer approved by {', '.join(withdrawn)}"))
    if bool(cur.get('needs_approval')) != bool(prev.get('needs_approval')):
        events.append(event_on_head(cur, 'approval_label', "a person's approval is "
                                    f"{'now' if cur.get('needs_approval') else 'no longer'} asked for"))
    return events


def find_and_remember_uncounted_approval(prev, cur):
    """Told once for as long as the approval stays uncounted on a head, and again on the same head when it counted in
    between: `uncounted_head` remembers it only while it is uncounted."""
    if not uncounted(cur):
        return []
    cur['uncounted_head'] = cur['head']
    if prev.get('uncounted_head') == cur['head']:
        return []
    return [event_on_head(cur, 'approval_not_counted', 'approved by the App but GitHub does not count it')]


def find_and_remember_stalled_merge(prev, cur):
    """Told once for each head: `stalled_head` remembers it, also while the pull request does not stall."""
    if stalled(cur) and stalled(prev) and prev.get('head') == cur['head'] and prev.get('stalled_head') != cur['head']:
        cur['stalled_head'] = cur['head']
        return [event_on_head(cur, 'armed_not_merging', 'armed and mergeable but not merged')]
    if prev.get('stalled_head'):
        cur['stalled_head'] = prev['stalled_head']
    return []


def find_and_remember_ready_head(prev, cur):
    """Told when the head becomes ready, and again for each WAIT of the gate: `ready_head` and `gate_wait_told`
    remember it."""
    ready = (cur['approved_on_head'] and not uncounted(cur) and not cur['auto_merge']
             and all(cur['checks'].get(c) == CheckResult.SUCCESS for c in cur['required']))
    told = prev.get('gate_wait_told')
    cur['ready_head'] = cur['head'] if ready else None
    cur['gate_wait_told'] = cur.get('gate_wait') if ready else told
    waits_again = cur.get('gate_wait') and cur['gate_wait'] != told
    if ready and (prev.get('ready_head') != cur['head'] or waits_again):
        return [event_on_head(cur, 'ready_for_gate', 'approved and all required checks green')]
    return []


def diff(prev, cur):
    """Events between two snapshots of one PR. prev=None means first sight: only terminal
    states and readiness are reported, so a restart does not replay old history. What was told
    is remembered in `cur`, which the next look gets as `prev`."""
    first_sight, prev = not prev, prev or {}
    if cur['merged'] and not prev.get('merged'):
        return [event(cur, 'merged', 'merged')]
    if cur['state'] == 'closed' and prev.get('state') != 'closed':
        return [event(cur, 'closed', 'closed without merge')]
    if cur['state'] != 'open':
        return []
    return [*([] if first_sight else find_changes(prev, cur)),
            *find_and_remember_uncounted_approval(prev, cur),
            *find_and_remember_stalled_merge(prev, cur),
            *find_and_remember_ready_head(prev, cur)]
