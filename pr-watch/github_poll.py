"""Read-only GitHub poll for pr-watch: one snapshot per watched pull request, and a pure diff
that turns two snapshots into events. Never writes to GitHub.

Events (each names the PR and head):
  merged            the PR merged                       -> conductor closes the Story
  closed            closed without merging              -> conductor tells the user
  conflict          GitHub now reports a merge conflict -> conductor dispatches a fix
  check_failed      a check on the head newly failed    -> conductor treats it as review feedback
  human_feedback    the owner commented or reviewed     -> conductor reads it (as data) and decides
  ready_for_gate    approved by the App on this head, every required check green, not armed
                    -> conductor runs the merge gate
  approval_not_counted
                    the App approved this head but GitHub still reports REVIEW_REQUIRED (the App
                    lacks write access) -> conductor tells the user; a setup problem
  armed_not_merging auto-merge is on and GitHub has reported the PR mergeable for a whole interval,
                    yet it is still open -> conductor runs the merge gate with --rearm
"""

GREEN = {'success', 'neutral', 'skipped'}


def stalled(snap):
    """Armed, approved, every required check green and GitHub says mergeable: it should merge."""
    return bool(snap) and snap.get('state') == 'open' and bool(snap.get('auto_merge')) \
        and bool(snap.get('approved_on_head')) and snap.get('review_decision') != 'REVIEW_REQUIRED' \
        and snap.get('mergeable_state') == 'clean' \
        and all(snap.get('checks', {}).get(c) == 'success' for c in snap.get('required', []))


def snapshot(gh, number, owner_login, bot_login, required):
    pr = gh.get(f'pulls/{number}')
    head = pr['head']['sha']
    reviews = gh.get(f'pulls/{number}/reviews', paginate=True)
    comments = gh.get(f'issues/{number}/comments', paginate=True)
    runs = gh.get(f'commits/{head}/check-runs?per_page=100').get('check_runs', [])
    combined = gh.get(f'commits/{head}/status')
    checks = {}
    for run in sorted(runs, key=lambda r: r.get('completed_at') or r.get('started_at') or ''):
        checks[run['name']] = ('pending' if run.get('status') != 'completed'
                               else ('success' if run.get('conclusion') in GREEN else 'failure'))
    for st in combined.get('statuses', []):
        state = st.get('state')
        checks[st['context']] = 'success' if state == 'success' else ('pending' if state == 'pending' else 'failure')
    bot = [r for r in reviews if (r.get('user') or {}).get('login') == bot_login
           and r.get('state') in ('APPROVED', 'CHANGES_REQUESTED')]
    bot.sort(key=lambda r: r.get('submitted_at') or '')
    approved = bool(bot) and bot[-1].get('state') == 'APPROVED' and bot[-1].get('commit_id') == head
    owner, name = gh.owner, gh.name
    gql = gh.graphql('query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n)'
                     '{pullRequest(number:$p){reviewDecision}}}', {'o': owner, 'n': name, 'p': number})
    review_decision = gql['repository']['pullRequest']['reviewDecision']
    owner_items = sorted(
        [f"comment:{c['id']}" for c in comments if (c.get('user') or {}).get('login') == owner_login] +
        [f"review:{r['id']}" for r in reviews if (r.get('user') or {}).get('login') == owner_login
         and (r.get('body') or '').strip()])
    return {
        'number': number, 'title': pr.get('title'), 'head': head, 'state': pr.get('state'),
        'merged': bool(pr.get('merged')), 'mergeable_state': pr.get('mergeable_state'),
        'auto_merge': bool(pr.get('auto_merge')), 'checks': checks, 'approved_on_head': approved,
        'owner_items': owner_items, 'required': list(required), 'branch': pr['head'].get('ref'),
        'review_decision': review_decision,
    }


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
        for name, state in sorted(cur['checks'].items()):
            before = prev.get('checks', {}).get(name) if same_head else None
            if state == 'failure' and before != 'failure':
                ev('check_failed', f'pr#{n} head={head} check {name} failed')
        new_items = [x for x in cur['owner_items'] if x not in set(prev.get('owner_items', []))]
        if new_items:
            ev('human_feedback', f"pr#{n} new owner feedback: {', '.join(new_items)}")
    if cur['approved_on_head'] and cur.get('review_decision') == 'REVIEW_REQUIRED':
        if not prev or prev.get('uncounted_head') != cur['head']:
            ev('approval_not_counted', f'pr#{n} head={head} approved by the App but GitHub does not count it')
        cur['uncounted_head'] = cur['head']
    if stalled(cur) and stalled(prev or {}) and prev.get('head') == cur['head'] \
            and prev.get('stalled_head') != cur['head']:
        ev('armed_not_merging', f'pr#{n} head={head} armed and mergeable but not merged')
        cur['stalled_head'] = cur['head']
    elif prev and prev.get('stalled_head'):
        cur['stalled_head'] = prev['stalled_head']
    ready = (cur['approved_on_head'] and cur.get('review_decision') != 'REVIEW_REQUIRED' and not cur['auto_merge']
             and all(cur['checks'].get(c) == 'success' for c in cur['required']))
    was_ready = bool(prev) and prev.get('ready_head') == cur['head']
    if ready and not was_ready:
        ev('ready_for_gate', f'pr#{n} head={head} approved and all required checks green')
    cur['ready_head'] = cur['head'] if ready else (prev or {}).get('ready_head')
    return events
