"""Puts the conditions of the merge gate together to its one answer. Library only."""
from commands.gate.conditions import (app_approval_is_missing, app_approval_is_not_counted, approver_set_the_label,
                                      author_is_not_the_owner, auto_merge_was_turned_off, base_is_another_branch,
                                      changed_lines, changes_are_not_reviewed, changes_are_requested,
                                      feedback_is_not_acknowledged, github_would_merge_now, kit_is_paused,
                                      label_is_set_without_approvers, mergeability_is_unknown, person_has_to_approve,
                                      policy_check_is_not_required, protection_wants_another_approval,
                                      pull_request_has_a_conflict, pull_request_is_a_draft, pull_request_is_missing,
                                      pull_request_is_not_open, pull_request_is_too_large, required_check_results,
                                      required_checks_are_not_finished, required_checks_have_failed, story_has_no_tasks,
                                      story_is_closed, story_is_stopped, task_records_are_missing, tasks_are_not_ready,
                                      unknown_words_in_record)
from shared.github.approvals import approvers
from shared.github.merge_decision import Decision


def decide(cfg, story, pr, commits, reviews, comments, check_runs, combined_status, branch,
           task_statuses, bot_login, review_decision=None, files=None, app_counts=None,
           label_events=None, unreviewed=(), link_holds=()):
    """(decision, detail), from GitHub's own JSON and the Story's record. Of the conditions for DENY the first that does
    not hold answers; for HOLD and for WAIT all of them are asked, and every reason is named.

    app_counts    whether GitHub counts the App's approval of this head (None: not known)
    unreviewed    what unreviewed_ranges() found
    link_holds    what board_differences() found
    """
    owner_login, base_branch, check_names = cfg['owner_login'], cfg['base_branch'], cfg.get('checks', {})
    deny = (kit_is_paused(cfg)
            or pull_request_is_missing(pr)
            or pull_request_is_not_open(pr)
            or pull_request_is_a_draft(pr)
            or base_is_another_branch(pr, base_branch)
            or author_is_not_the_owner(pr, owner_login)
            or story_is_closed(story))
    if deny:
        return Decision.DENY, ' '.join(deny)

    head, auto_merge_on = pr['head']['sha'], bool(pr.get('auto_merge'))
    hold, wait = [], []
    hold += unknown_words_in_record(story)
    hold += link_holds
    hold += auto_merge_was_turned_off(story, head, auto_merge_on)
    hold += story_is_stopped(story)
    hold += tasks_are_not_ready(story, commits, task_statuses, check_names)
    hold += story_has_no_tasks(story)
    hold += task_records_are_missing(cfg, story, files)
    hold += changes_are_not_reviewed(cfg, unreviewed)
    hold += feedback_is_not_acknowledged(cfg, story, commits, reviews, comments)
    hold += changes_are_requested(cfg, reviews, bot_login, head, review_decision)
    wait += app_approval_is_missing(reviews, bot_login, head)
    hold += app_approval_is_not_counted(reviews, bot_login, head, review_decision, app_counts)
    check_results = required_check_results(cfg, branch, check_runs, combined_status)
    hold += required_checks_have_failed(check_results)
    wait += required_checks_are_not_finished(check_results)
    hold += pull_request_has_a_conflict(pr)
    wait += mergeability_is_unknown(pr)
    lines, max_changed_lines = changed_lines(pr), cfg['limits']['max_changed_lines']
    exceptions = pull_request_is_too_large(lines, max_changed_lines) + approver_set_the_label(cfg, label_events)
    hold += label_is_set_without_approvers(cfg, pr, label_events)
    hold += policy_check_is_not_required(cfg, branch, check_names, exceptions)
    needs_person = person_has_to_approve(cfg, reviews, head, exceptions)

    if hold:
        return Decision.HOLD, ' '.join(dict.fromkeys(hold))
    if wait and not (auto_merge_on and needs_person):   # it would merge as soon as the wait is over
        return Decision.WAIT, ' '.join(dict.fromkeys(wait))
    if needs_person and not approvers(cfg):
        return Decision.ESCALATE_SIZE, f'lines={lines} cap={max_changed_lines}'
    if needs_person:
        return Decision.WAIT_HUMAN_APPROVAL, f"{head} {' '.join(exceptions)}"
    if protection_wants_another_approval(review_decision, app_counts):
        return Decision.WAIT_HUMAN_APPROVAL, f'{head} branch_protection'
    if auto_merge_on and github_would_merge_now(pr):
        return Decision.STALLED, f'{head} lines={lines}'
    if auto_merge_on:
        return Decision.WAIT, 'already_armed'
    return Decision.ARM, f'{head} lines={lines}'
