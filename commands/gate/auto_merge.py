"""Turns GitHub's auto-merge on and off as the merge gate decided, and keeps in the record what it did."""
import json
import subprocess
import sys

from shared.connections import GH_TIMEOUT_SECONDS
from shared.github.checks import protected_contexts
from shared.github.merge_decision import Decision
from shared.github.posts import LeakFound, post_check_run
from shared.settings import GateMode
from shared.story.records import read_record, write_auto_merge, write_auto_merge_off_by_person, write_gate_wait
from shared.story.status import StoryState

# Auto-merge must not stay on.
STOPS = (Decision.HOLD, Decision.WAIT_HUMAN_APPROVAL, Decision.ESCALATE_SIZE, Decision.DENY)


def follow_decision(cfg, story_key, pr, branch, decision, detail, rearm):
    """What --arm does with the gate's answer, or --rearm."""
    if decision in STOPS:
        if decision == Decision.WAIT_HUMAN_APPROVAL:
            set_policy_check(cfg, branch, pr['head']['sha'], decision, detail)
        turn_off(cfg, story_key, pr)
        return
    if decision == (Decision.STALLED if rearm else Decision.ARM):
        turn_on(cfg, story_key, pr, branch, detail, rearm)
        return
    if decision in (Decision.WAIT, Decision.STALLED):
        note_wait(cfg, story_key, pr, decision, detail)


def turn_on(cfg, story_key, pr, branch, detail, rearm):
    """Switch auto-merge on, with `rearm` off first. In observe mode only the policy check is set."""
    if not rearm:
        set_policy_check(cfg, branch, pr['head']['sha'], Decision.ARM, detail)
    if cfg.get('mode') == GateMode.OBSERVE:
        print(f"WOULD {'re-arm' if rearm else 'arm'} pr={pr['number']} (mode=observe; ask the user)")
        return
    if rearm:
        disarm(cfg, story_key, pr['number'])
    arm(cfg, story_key, pr['number'], pr['head']['sha'])


def set_policy_check(cfg, branch, head, decision, detail):
    """Tell GitHub, on this exact head, whether the exception rules are met. Only when branch
    protection asks for it. A head without the check, or with a running one, does not merge."""
    name = cfg.get('checks', {}).get('policy')
    if not name or name not in protected_contexts(branch):
        return
    from shared.github.api import GitHubApp
    if decision == Decision.ARM:
        conclusion, title = 'success', 'No open exception'
        summary = ('Within the size limit and not marked for approval, or approved by a designated person on this '
                   'commit.')
    else:
        conclusion, title = None, 'Waiting for a person to approve this commit'
        summary = f"Reason: {detail.split(' ', 1)[-1]}. An approval counts only on this commit."
    try:
        post_check_run(GitHubApp(cfg), head, name, title, summary, conclusion)
    except LeakFound as leak:
        sys.exit(f'REFUSED {leak}')
    print(f"POLICY {name}={conclusion or 'in_progress'} sha={head[:12]}")


def gh_pr(cfg, what, *args, timeout_seconds=GH_TIMEOUT_SECONDS):
    try:     # `devloop story` waits while the gate runs
        out = subprocess.run(['gh', 'pr', *args, '-R', cfg['repo']], capture_output=True, text=True,
                             timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        sys.exit(f'FAILED {what}: gh gave no answer')
    if out.returncode != 0:
        sys.exit(f'FAILED {what}: {(out.stderr or out.stdout).strip()[:300]}')
    return out.stdout


def arm(cfg, story_key, pr_number, head):
    """Arm GitHub's auto-merge as the repository owner (gh), pinned to the checked head."""
    gh_pr(cfg, f'arm pr={pr_number}', 'merge', str(pr_number), '--auto', '--squash', '--match-head-commit', head)
    write_auto_merge(cfg, story_key, head)
    info = json.loads(gh_pr(cfg, f'view pr={pr_number}', 'view', str(pr_number), '--json',
                            'autoMergeRequest,headRefOid,state') or '{}')
    armed = bool(info.get('autoMergeRequest')) or info.get('state') == 'MERGED'
    print(f"ARMED pr={pr_number} head={head[:12]} state={info.get('state')} auto_merge={armed}")


def disarm(cfg, story_key, pr_number, why=None):
    gh_pr(cfg, f'disarm pr={pr_number}', 'merge', str(pr_number), '--disable-auto')
    write_auto_merge(cfg, story_key, None, why)
    print(f'DISARMED pr={pr_number}')


def turn_off(cfg, story_key, pr, why=None):
    """Switch auto-merge off if it is on, in every mode. When GitHub already shows it off although
    the gate had switched it on, the record learns that. True when something was switched off."""
    if not pr or pr.get('merged'):
        # `devloop story merged` does not come for a Story that was given up.
        if why and pr and read_record(cfg, story_key)['state'] == StoryState.ABANDONED:
            write_auto_merge(cfg, story_key, None, why)
        return False
    if pr.get('state') != 'open':
        write_auto_merge(cfg, story_key, None)
    elif pr.get('auto_merge'):
        disarm(cfg, story_key, pr['number'], why)
        return True
    else:
        write_auto_merge_off_by_person(cfg, story_key, pr['head']['sha'])
    return False


def note_wait(cfg, story_key, pr, decision, detail):
    """Nothing to do now. When auto-merge is on, the record says so too, also when this script died
    right after arming or a person switched it on. Unless only the merge itself is awaited,
    devloop-pr-watch has to wake the conductor again."""
    if pr.get('auto_merge'):
        write_auto_merge(cfg, story_key, pr['head']['sha'])
    if decision == Decision.WAIT and detail != 'already_armed':
        write_gate_wait(cfg, story_key)
