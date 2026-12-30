"""What the checks say about a commit and which it needs, read the same way by the merge gate and by devloop-pr-watch.
Library only."""
from enum import StrEnum

GREEN = {'success', 'neutral', 'skipped'}       # GitHub's words: with these conclusions a completed run is no failure


class CheckResult(StrEnum):
    """The kit's words for a check run and for a commit status. GitHub has more, such as `cancelled` or `error`."""
    SUCCESS = 'success'
    FAILURE = 'failure'             # also a conclusion or a commit status that the kit does not know
    PENDING = 'pending'             # not completed yet


def newest_check_results(check_runs, combined_status):
    """{name of the check: its CheckResult}: of several runs with one name the newest counts, and a commit status before
    a run. GitHub gives only the newest status of each name. A run without a name or a status without a context is an
    error."""
    results = {}
    for run in sorted(check_runs, key=lambda run: run.get('completed_at') or run.get('started_at') or ''):
        results[run['name']] = result_of_run(run)
    for status in combined_status.get('statuses', []):
        results[status['context']] = result_of_commit_status(status)
    return results


def result_of_run(run):
    if run.get('status') != 'completed':
        return CheckResult.PENDING
    return CheckResult.SUCCESS if run.get('conclusion') in GREEN else CheckResult.FAILURE


def result_of_commit_status(status):
    commit_state = status.get('state')
    if commit_state == CheckResult.SUCCESS:
        return CheckResult.SUCCESS
    return CheckResult.PENDING if commit_state == CheckResult.PENDING else CheckResult.FAILURE


def protected_contexts(branch):
    prot = (branch or {}).get('protection') or {}
    return list((prot.get('required_status_checks') or {}).get('contexts') or [])


def required_contexts(branch, cfg):
    """Check names that must be green before arming: what branch protection requires (workplace
    checks as the fallback) and always the kit's own two. The policy check is left out: the
    gate sets it itself, after the rest is green."""
    checks = cfg.get('checks', {})
    names = protected_contexts(branch) or [checks[k] for k in ('ci',) if checks.get(k)]
    names += [checks[k] for k in ('codex', 'final') if checks.get(k)]
    return [n for n in dict.fromkeys(names) if n != checks.get('policy')]
