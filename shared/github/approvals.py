#!/usr/bin/env python3
"""What people say on a pull request, read the same way by the merge gate and by devloop-pr-watch.
Library only.

Most pull requests merge without a person. Two kinds wait for one: a change larger than
limits.max_changed_lines, and a pull request an approver marked with the label
merge_policy.manual_approval_label. Only a GitHub review by someone in merge_policy.approvers
counts, and only on the current head: not the App's approval, not a comment, not a status on the board.
"""
OPINIONS = ('APPROVED', 'CHANGES_REQUESTED', 'DISMISSED')


def login_of(item):
    return ((item or {}).get('user') or {}).get('login') or ''


def approvers(cfg):
    """Lower-case logins that may approve. The pull request author never can."""
    owner = (cfg.get('owner_login') or '').lower()
    return {a.lower() for a in (cfg.get('merge_policy') or {}).get('approvers') or [] if a.lower() != owner}


def latest_opinions(reviews):
    """{login: their newest approval, change request or dismissed review}. Plain comments do not
    replace an opinion, as on GitHub."""
    out = {}
    for rv in sorted(reviews, key=lambda r: (r.get('submitted_at') or '', r.get('id') or 0)):
        if rv.get('state') in OPINIONS:
            out[login_of(rv)] = rv
    return out


def approved_by(cfg, reviews, head):
    """Approvers whose standing opinion is an approval of exactly this commit."""
    allowed = approvers(cfg)
    return sorted(login for login, rv in latest_opinions(reviews).items()
                  if login.lower() in allowed and rv['state'] == 'APPROVED' and rv.get('commit_id') == head)


def feedback(cfg, reviews, comments):
    """[(id text, time)] of what people wrote that someone has to read: comments by the owner or an
    approver, and their reviews that only comment. An approval or a change request is an opinion,
    not feedback, even when it has a text."""
    owner, allowed = (cfg.get('owner_login') or '').lower(), approvers(cfg)
    out = []
    for c in comments:
        if login_of(c).lower() in allowed | {owner}:
            out.append((f"comment:{c['id']}", c.get('created_at')))
    for rv in reviews:
        who = login_of(rv).lower()
        # An approver's inline comments arrive as a COMMENTED review without a text of its own.
        if rv.get('state') == 'COMMENTED' and (who in allowed or (who == owner and (rv.get('body') or '').strip())):
            out.append((f"review:{rv['id']}", rv.get('submitted_at')))
    return out


def marked_for_approval(cfg, label_events):
    """Did an approver ask for a person's approval on this pull request? The newest labelled or
    unlabelled event by an approver decides; the same label set or removed by anyone else, the
    agents' own account included, changes nothing."""
    label = ((cfg.get('merge_policy') or {}).get('manual_approval_label') or '').lower()
    allowed, wanted = approvers(cfg), False
    for ev in label_events or []:
        if ev.get('event') in ('labeled', 'unlabeled') and label \
                and ((ev.get('label') or {}).get('name') or '').lower() == label \
                and ((ev.get('actor') or {}).get('login') or '').lower() in allowed:
            wanted = ev['event'] == 'labeled'
    return wanted


def has_label(cfg, pr):
    label = ((cfg.get('merge_policy') or {}).get('manual_approval_label') or '').lower()
    return bool(label) and label in {(x.get('name') or '').lower() for x in pr.get('labels') or []}


def review_facts(gh, number, head):
    """(reviewDecision, does the App's approval of this head count for GitHub). GitHub counts only
    reviewers with write access, which is what `writersOnly` lists."""
    data = gh.graphql(
        'query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n){pullRequest(number:$p){'
        'reviewDecision latestOpinionatedReviews(first:100,writersOnly:true)'
        '{nodes{author{login} state commit{oid}}}}}}', {'o': gh.owner, 'n': gh.name, 'p': number})
    pr = data['repository']['pullRequest']
    slug = gh.bot_login.removesuffix('[bot]')   # GraphQL names the bot without the suffix
    counts = any(((r.get('author') or {}).get('login')) == slug and r['state'] == 'APPROVED'
                 and (r.get('commit') or {}).get('oid') == head
                 for r in (pr.get('latestOpinionatedReviews') or {}).get('nodes') or [])
    return pr['reviewDecision'], counts
