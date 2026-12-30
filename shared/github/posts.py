"""What the kit posts on GitHub as its App, one function for each thing. Library only.

Each function looks for leaks in every text it was given before its first request, and raises LeakFound on a hit:
nothing was posted then. Otherwise it returns the line that says what was posted.
"""
import urllib.parse

from shared.leaks import scan_text

# The rest of a longer text is cut off.
DESCRIPTION_MAX_CHARACTERS = 140
TITLE_MAX_CHARACTERS = 255
SUMMARY_MAX_CHARACTERS = 65000


class LeakFound(RuntimeError):
    """`text_name` is the parameter whose text must not be published, `kinds` are the kinds of shared/leaks.py in it."""

    def __init__(self, text_name, kinds):
        super().__init__(f"leak_check: {', '.join(kinds)} in the {text_name}")
        self.text_name = text_name
        self.kinds = kinds


def refuse_leaks(**texts):
    """Raise LeakFound for the first of these texts with a hit. One that was not given is None."""
    for text_name, text in texts.items():
        kinds = sorted({kind for kind, _ in scan_text(text or '')})
        if kinds:
            raise LeakFound(text_name, kinds)


def post_commit_status(gh, sha, context, state, description, target_url=None):
    refuse_leaks(description=description, context=context, target_url=target_url)
    body = {'state': state, 'context': context, 'description': description[:DESCRIPTION_MAX_CHARACTERS]}
    if target_url:
        body['target_url'] = target_url
    gh.post(f'/statuses/{sha}', body)
    return f'STATUS {context}={state} sha={sha[:12]}'


def post_check_run(gh, sha, name, title, summary, conclusion=None, details_url=None):
    """Without a conclusion the check run is in progress."""
    refuse_leaks(summary=summary, title=title, name=name, details_url=details_url)
    body = {'name': name, 'head_sha': sha,
            'output': {'title': title[:TITLE_MAX_CHARACTERS], 'summary': summary[:SUMMARY_MAX_CHARACTERS]}}
    if conclusion:
        body.update(status='completed', conclusion=conclusion)
    else:
        body.update(status='in_progress')
    if details_url:
        body['details_url'] = details_url
    check_run = gh.post('/check-runs', body)
    return f"CHECK {name}={conclusion or 'in_progress'} sha={sha[:12]} url={check_run.get('html_url')}"


def post_pull_request_review(gh, pr, event, body, commit):
    refuse_leaks(body=body)
    review = gh.post(f'/pulls/{pr}/reviews', {'commit_id': commit, 'event': event, 'body': body})
    return f"REVIEW {event} pr={pr} sha={commit[:12]} id={review.get('id')} url={review.get('html_url')}"


def post_pull_request_comment(gh, pr, body):
    refuse_leaks(body=body)
    comment = gh.post(f'/issues/{pr}/comments', {'body': body})
    return f"COMMENT pr={pr} url={comment.get('html_url')}"


def post_issue_or_comment(gh, title, body):
    """A comment on the App's open issue with this title, or a new issue when there is none."""
    refuse_leaks(body=body, title=title)
    creator = urllib.parse.quote(gh.bot_login)
    open_issues = gh.get(f'/repos/{gh.owner}/{gh.name}/issues?state=open&creator={creator}', paginate=True)
    same_title = [issue for issue in open_issues if issue.get('title') == title and 'pull_request' not in issue]
    if same_title:
        number = same_title[0]['number']
        comment = gh.post(f'/issues/{number}/comments', {'body': body})
        return f"ISSUE_COMMENT number={number} url={comment.get('html_url')}"
    issue = gh.post('/issues', {'title': title, 'body': body})
    return f"ISSUE number={issue['number']} url={issue['html_url']}"
