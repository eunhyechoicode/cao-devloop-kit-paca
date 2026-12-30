"""The conditions of the merge gate, one function each, in the order in which decision.py asks them. Library only.

A condition gives back the list of what stands against the merge, in the words that the gate prints: an empty one when
it holds. Only the last three answer yes or no. Nothing here makes a request, prints or writes."""
from datetime import datetime

from shared.github.approvals import approved_by, approvers, feedback, has_label, latest_opinions, marked_for_approval
from shared.github.checks import CheckResult, newest_check_results, protected_contexts, required_contexts
from shared.story.record_questions import is_human
from shared.story.status import CLOSED, StopReason, StoryState, TaskStatus
from shared.story.task_records_folders import folder_of_all_task_records, story_folder_name


# ---------------------------------------------------------------- out of scope: DENY

def kit_is_paused(cfg):
    return ['paused'] if cfg.get('paused') else []


def pull_request_is_missing(pr):
    return [] if pr else ['no_pull_request']


def pull_request_is_not_open(pr):
    if pr.get('state') == 'open':
        return []
    return [f"state={pr.get('state')}{' merged' if pr.get('merged') else ''}"]


def pull_request_is_a_draft(pr):
    return ['draft'] if pr.get('draft') else []


def base_is_another_branch(pr, base_branch):
    base = (pr.get('base') or {}).get('ref')
    return [] if base == base_branch else [f'base={base}']


def author_is_not_the_owner(pr, owner_login):
    author = (pr.get('user') or {}).get('login')
    return [] if author == owner_login else [f'author={author}']


def story_is_closed(story):
    return ['story_closed'] if story.get('state') in CLOSED else []


# ---------------------------------------------------------------- the Story and its tasks

def unknown_words_in_record(story):
    """The state, the reason for the stop and the statuses of the tasks that are in none of the enums: nothing can be
    decided by such a word. One that is not there is no unknown one."""
    stop = story.get('blocked') or {}
    words = [('state', story.get('state'), StoryState), ('reason', stop.get('reason'), StopReason)]
    words += [(f"status:{task['key']}", task.get('status'), TaskStatus) for task in story.get('tasks', [])]
    return [f"unknown_{field}:{word}:allowed={','.join(enum)}" for field, word, enum in words
            if word is not None and word not in enum]


def auto_merge_was_turned_off(story, head, auto_merge_on):
    """The gate had armed this head, or found auto-merge off on it before."""
    if auto_merge_on or head not in [(story.get(field) or {}).get('head') for field in ('armed', 'auto_merge_off')]:
        return []
    return ['auto_merge_turned_off']


def story_is_stopped(story):
    stop_reason = (story.get('blocked') or {}).get('reason')
    if not stop_reason or stop_reason == StopReason.HUMAN_APPROVAL:
        return []
    return [f'story_blocked:{stop_reason}']


def tasks_are_not_ready(story, commits, task_statuses, check_names):
    """Task by task: a person's task is done, and one of the team is done and reviewed on its own last commit, which
    is what merges."""
    commit_shas = {commit.get('sha') for commit in commits}
    reasons = []
    for task in story.get('tasks', []):
        if is_human(task):
            reasons += persons_task_is_open(task)
            continue
        not_done = task_is_not_done(task)
        if not_done:
            reasons += not_done
            continue
        reasons += task_commit_is_not_in_pull_request(task, commit_shas)
        commit_states = task_statuses.get(task.get('head') or '', {})
        review_check, filter_check = check_names['task_review'], check_names['task_filter']
        reasons += task_review_is_not_finished(task, commit_states, review_check)
        reasons += task_filter_has_not_passed(task, commit_states, filter_check)
    return reasons


def persons_task_is_open(task):
    """One for after the merge may be."""
    if task.get('after_merge') or task.get('status') == TaskStatus.DONE:
        return []
    return [f"human_task_open:{task['key']}"]


def task_is_not_done(task):
    return [] if task.get('status') == TaskStatus.DONE else [f"task_not_done:{task['key']}"]


def task_commit_is_not_in_pull_request(task, commit_shas):
    return [] if task.get('head') in commit_shas else [f"task_commit_not_in_pr:{task['key']}"]


def task_review_is_not_finished(task, commit_states, review_check):
    """The review may have failed: the filter weighed its blockers and passed."""
    if commit_states.get(review_check) in (CheckResult.SUCCESS, CheckResult.FAILURE):
        return []
    return [f"task_review_missing:{task['key']}:{review_check}={commit_states.get(review_check, 'none')}"]


def task_filter_has_not_passed(task, commit_states, filter_check):
    if commit_states.get(filter_check) == CheckResult.SUCCESS:
        return []
    return [f"task_review_missing:{task['key']}:{filter_check}={commit_states.get(filter_check, 'none')}"]


def story_has_no_tasks(story):
    return [] if story.get('tasks') else ['story_has_no_tasks']


# ---------------------------------------------------------------- the files of the pull request

def task_records_folder(cfg):
    """The folder of all Stories' task records, with the `/` at its end, or '' when the settings ask for none."""
    if not (cfg.get('doc_tasks') or {}).get('enabled'):
        return ''
    return folder_of_all_task_records(cfg) + '/'


def task_records_are_missing(cfg, story, files):
    records_folder = task_records_folder(cfg)
    if not records_folder or files is None:
        return []
    story_folder = f'{records_folder}{story_folder_name(story)}/'
    changed_files = {file.get('filename') for file in files}
    pages = ['README.md'] + [f"{task['key']}.md" for task in story.get('tasks', [])]
    missing = [page for page in pages if story_folder + page not in changed_files]
    return [f"doc_tasks_missing:{story_folder}{','.join(missing)}"] if missing else []


def changes_are_not_reviewed(cfg, unreviewed):
    """Only the task records may change outside the reviewed commits."""
    records_folder = task_records_folder(cfg)
    files, since = [], None
    for start, changed_files in unreviewed:
        others = [file for file in changed_files if not (records_folder and file.startswith(records_folder))]
        if others:
            files, since = others + files, start
    if not files:
        return []
    files = list(dict.fromkeys(files))
    return [f"unreviewed_changes:{','.join(files[:5])}{',...' if len(files) > 5 else ''}:since={since}"]


# ---------------------------------------------------------------- what people and the App said

def to_datetime(timestamp):
    return datetime.fromisoformat(timestamp.replace('Z', '+00:00')) if timestamp else None


def feedback_is_not_acknowledged(cfg, story, commits, reviews, comments):
    """Only what came after the last commit has to be."""
    commit_times = (to_datetime(((commit.get('commit') or {}).get('committer') or {}).get('date'))
                    for commit in commits)
    last_commit_at = max((time for time in commit_times if time), default=None)
    acknowledged = {str(number) for number in story.get('acked_comments', [])}
    return [f'human_feedback:{name}' for name, written_at in feedback(cfg, reviews, comments)
            if name.split(':', 1)[1] not in acknowledged and to_datetime(written_at) and last_commit_at
            and to_datetime(written_at) > last_commit_at]


def changes_are_requested(cfg, reviews, bot_login, head, review_decision):
    """By a review of this head, or by an approver's of any head. GitHub may also count one that is neither."""
    opinions, approver_logins = latest_opinions(reviews), approvers(cfg)
    change_requests = [review for login, review in opinions.items() if review['state'] == 'CHANGES_REQUESTED'
                       and (review.get('commit_id') == head or login.lower() in approver_logins)]
    if change_requests:
        return [f"changes_requested:review:{review.get('id')}" for review in change_requests]
    app_review = opinions.get(bot_login) or {}
    if review_decision == 'CHANGES_REQUESTED' and app_review.get('state') != 'CHANGES_REQUESTED':
        return ['changes_requested:github']
    return []


def app_approval_is_missing(reviews, bot_login, head):
    app_review = latest_opinions(reviews).get(bot_login) or {}
    if app_review.get('state') == 'APPROVED' and app_review.get('commit_id') == head:
        return []
    return ['approval_missing_on_head']


def app_approval_is_not_counted(reviews, bot_login, head, review_decision, app_counts):
    """GitHub still wants a review, as the App lacks Contents: write. Its reviewDecision is null when it wants none."""
    if app_approval_is_missing(reviews, bot_login, head) or review_decision != 'REVIEW_REQUIRED' or app_counts:
        return []
    return ['approval_not_counted']


# ---------------------------------------------------------------- the required checks and GitHub's own word

def required_check_results(cfg, branch, check_runs, combined_status):
    """{name of a required check: its CheckResult, or None when it has none}. A run without a name and a status without
    a context can be none of them."""
    named_runs = [run for run in check_runs if run.get('name') is not None]
    named_statuses = [status for status in (combined_status or {}).get('statuses', [])
                      if status.get('context') is not None]
    newest = newest_check_results(named_runs, {'statuses': named_statuses})
    return {name: newest.get(name) for name in required_contexts(branch, cfg)}


def required_checks_have_failed(check_results):
    return [f'check_failed:{name}' for name, check_result in check_results.items()
            if check_result == CheckResult.FAILURE]


def required_checks_are_not_finished(check_results):
    return [f"check_{check_result or 'missing'}:{name}" for name, check_result in check_results.items()
            if check_result not in (CheckResult.SUCCESS, CheckResult.FAILURE)]


def pull_request_has_a_conflict(pr):
    return ['conflict'] if pr.get('mergeable') is False or pr.get('mergeable_state') == 'dirty' else []


def mergeability_is_unknown(pr):
    return ['mergeable_unknown'] if pr.get('mergeable') is None else []


# ---------------------------------------------------------------- the exceptions that need a person

def changed_lines(pr):
    return int(pr.get('additions') or 0) + int(pr.get('deletions') or 0)


def pull_request_is_too_large(lines, max_changed_lines):
    return [f'size:lines={lines},cap={max_changed_lines}'] if lines > max_changed_lines else []


def approver_set_the_label(cfg, label_events):
    return ['label'] if marked_for_approval(cfg, label_events) else []


def label_is_set_without_approvers(cfg, pr, label_events):
    if approver_set_the_label(cfg, label_events) or not has_label(cfg, pr) or approvers(cfg):
        return []
    return ['approval_label_without_approvers']


def policy_check_is_not_required(cfg, branch, check_names, exceptions):
    """Without it in branch protection GitHub could merge a later head that nobody approved."""
    if not exceptions or not approvers(cfg) or check_names.get('policy') in protected_contexts(branch):
        return []
    return [f"policy_check_not_required:{check_names.get('policy')}"]


def person_has_to_approve(cfg, reviews, head, exceptions):
    return bool(exceptions) and not approved_by(cfg, reviews, head)


def protection_wants_another_approval(review_decision, app_counts):
    """GitHub counts the App's approval and still wants a review: branch protection wants someone else as well."""
    return review_decision == 'REVIEW_REQUIRED' and bool(app_counts)


def github_would_merge_now(pr):
    """With auto-merge on and the pull request still open, auto-merge missed its moment: it looks again only on
    events."""
    return pr.get('mergeable_state') == 'clean'
