#!/usr/bin/env python3
"""devloop-pr-watch: the kit's only poll. Zero model tokens. Every watch.interval_seconds it

  1. has the merge gate decide again for every Story whose auto-merge is on, also when the Story has ended;
     the gate turns it off when it must not stay on (`devloop merge_gate --guard`),
  2. reads every team agent's status, output counter and inbox from the CAO server,
  3. reads GitHub for the Story pull requests (read-only, as the App),
  4. wakes the conductor with one message when something real happened, and
  5. alerts you directly when the conductor itself is in trouble, when a Story stopped and
     waits for a person, when auto-merge was turned off or could not be checked, or when
     devloop-pr-watch cannot reach GitHub or CAO several times in a row.

  devloop pr_watch run [--dry-run]     loop forever (systemd runs this)
  devloop pr_watch once [--dry-run]    one tick, then exit; --dry-run delivers and notifies nothing
  devloop pr_watch test-notify         send one test alert through every configured user channel

It never creates, restarts or deletes an agent, and never writes to GitHub except the alert
issue and, through the gate, to turn auto-merge off: it never arms and never merges. GitHub can still
merge between two looks. Repeated findings are sent once, then again only every renotify_seconds while
they last; a stopped Story is sent once for each stop, and so is auto-merge that was turned off.
An alert that no channel took is sent again at the next tick.
Wakes are written ahead to state/devloop-pr-watch/pending.jsonl and removed only after CAO confirms them,
so a restart can repeat a wake but never lose one.
"""
import argparse
import fcntl
import json
import os
import subprocess
import sys
import time

from shared.paca.links import task_link
from shared.settings import board_on, load
from shared.settings_check import errors_and_empty
from shared.cao.api import Cao, CaoError
from shared.github.api import GitHubApp, GitHubError
from shared.alerts import notify_user
from shared.clock import time_text, utcnow
from shared.store import Store
from shared.old_pr_watch import old_pr_watch
from shared.paca.statuses import BoardStatus
from shared.team.record import read_team
from shared.team.roles import TeamRole
from shared.story.flow import closed_as
from shared.story.status import CLOSED, StoryState
from commands.merge_gate import EXIT, Decision, required_contexts
from shared.story.records import open_stories
from shared.write_file import write_in_one_step
from services.pr_watch.health import evaluate, parse_ts
from services.pr_watch.github_poll import diff, snapshot

SENDER = 'devloop-pr-watch'
# For one Story: one look must not hang on it, and the next one tries again. Longer than the gate's LOCK_SECONDS and
# GH_TIMEOUT_SECONDS together, or it would cut off a gate that only waits.
GATE_SECONDS = 120


# ---------------------------------------------------------------------------------------
def story_records(cfg):
    """{key: record} of every Story, also of those that ended. An unreadable one is left out."""
    out, sdir = {}, os.path.join(cfg['state_dir'], 'stories')
    for name in sorted(os.listdir(sdir)) if os.path.isdir(sdir) else []:
        if name.endswith('.json'):
            try:
                with open(os.path.join(sdir, name)) as fh:
                    out[name[:-5]] = json.load(fh)
            except (OSError, ValueError):
                continue
    return out


def ask_gate(cfg, story, dry_run):
    """(exit code, what the gate said). A dry run only has it decide."""
    cmd = [sys.executable, os.path.join(cfg['kit'], 'bin', 'devloop'), 'merge_gate', '--story', story]
    try:
        res = subprocess.run(cmd + ([] if dry_run else ['--guard']), capture_output=True, text=True,
                             timeout=GATE_SECONDS)
    except subprocess.TimeoutExpired:
        return None, f'no answer in {GATE_SECONDS} seconds'
    return res.returncode, '; '.join(res.stdout.splitlines() + res.stderr.splitlines()[-1:])[:300]


def armed_stories(cfg, store, alerts, counters, now, renotify, dry_run=False):
    """The gate looks again at every Story whose record says that auto-merge is on. Returns the alert keys of
    all that was found, and (key, wake line, title, body) of what is to be told now: a turn-off once, read
    from the record so that no crash loses it; a gate that could not look, every `renotify` seconds."""
    keys, new, in_use = [], [], 0
    for story, data in story_records(cfg).items():
        if not data.get('armed') or data.get('merged'):
            continue
        code, said = ask_gate(cfg, story, dry_run)
        if dry_run:
            print(f'DRY gate {story}: {said}')
            continue
        store.log(f'gate {story}: {said}')
        if code == EXIT[Decision.HOLD]:        # with --guard only for record_in_use: the next look tries again
            in_use = counters.get('record_in_use', 0) + 1
        if code == 0 or (code == EXIT[Decision.HOLD] and in_use < 2):
            continue
        keys.append(f'gate:{story}:{code}')     # a record in use must not hide a failure
        if due(alerts, keys[-1], now, renotify):
            new.append((keys[-1], f"- GATE not_checked: {story} pr#{data['pr']} auto-merge is on: {said}",
                        f'[devloop] {story}: auto-merge is on and the gate cannot check it',
                        f"Auto-merge is on for pull request #{data['pr']} ({story}), and the gate could not check it "
                        f'or turn it off: {said}. GitHub can merge it. If it must not, turn auto-merge off there.'))
    counters['record_in_use'] = in_use
    for story, data in story_records(cfg).items():
        off = data.get('turned_off')
        if not off:
            continue
        keys.append(f"gate:{story}:{off['at']}")
        if keys[-1] not in alerts:
            why = off['why'] + (f' ({closed_as(data)})' if data['state'] in CLOSED else '')
            new.append((keys[-1], f"- GATE turned_off: {story} pr#{data['pr']} {why}",
                        f'[devloop] {story}: auto-merge is not on any more',
                        f"Auto-merge was on for pull request #{data['pr']} ({story}). The gate looked again and "
                        f'decided `{why}`, so it is not on any more. The conductor decides what follows.'))
    return keys, new


def watched_prs(cfg, gh):
    """Open PRs recorded by the conductor, plus the owner's open story/* PRs it has not recorded.
    The pull request of a Story that was given up wakes nobody."""
    numbers, given_up = set(), set()
    for story in story_records(cfg).values():
        if story.get('pr') and story.get('state') == StoryState.PULL_REQUEST:
            numbers.add(int(story['pr']))
        elif story.get('pr') and story.get('state') == StoryState.ABANDONED:
            given_up.add(int(story['pr']))
    for pr in gh.get('pulls?state=open&per_page=50'):
        if (pr.get('user') or {}).get('login') == cfg['owner_login'] and pr['head']['ref'].startswith('story/'):
            numbers.add(int(pr['number']))
    return sorted(numbers - given_up)


def required_checks(cfg, gh):
    """The same checks the merge gate waits for."""
    try:
        branch = gh.get(f"branches/{cfg['base_branch']}")
    except GitHubError:
        branch = {}
    return required_contexts(branch, cfg)


def open_story_note(cfg):
    """What to do on the board when the conductor cannot: it is the only one that changes it."""
    keys = [k for k, d in open_stories(cfg).items() if not d.get('blocked')]
    if not keys:
        return ''
    note = f" {', '.join(keys)} is open."
    if board_on(cfg):
        refinement = cfg['paca']['statuses'][BoardStatus.REFINEMENT]
        note += (f' If it cannot go on, set it to {refinement} in Paca, with a comment that '
                 'says AGENT_FAILURE and which status it had. Set that status again before the conductor goes on.')
    return note


def stopped_stories(cfg, stories, alerts):
    """The Stories that stopped and wait for a person: (the alert key of each, the alerts not sent
    yet). A key names the Story and the time it stopped: one alert for each stop, however long. The link to
    the Story in Paca stands beside the text, because not every channel may carry it."""
    keys, new = [], []
    for story, data in stories.items():
        stop = data.get('blocked')
        if not stop:
            continue
        key = f"story:{story}:{stop.get('at')}"
        keys.append(key)
        if key not in alerts:
            where = f" Pull request #{stop['pr']}." if stop.get('pr') else ''
            link = task_link(cfg, story)
            new.append((key, f"[devloop] {story} stopped: {stop.get('reason')}",
                        f"{story} stopped with `{stop.get('reason')}` at step `{stop.get('step')}`: {stop.get('note')}"
                        f'{where} It stays stopped until a person answers the conductor.'
                        + (f' In Paca: {story}' if link else ''), *([link] if link else [])))
    return keys, new


def last_action(cfg):
    path = os.path.join(cfg['state_dir'], 'conductor-last-action')
    try:
        with open(path) as fh:
            return parse_ts(fh.read().strip())
    except OSError:
        return None


# ---------------------------------------------------------------------------------------
def flush_pending(cfg, store, cao, conductor_id, dry_run=False):
    path = store.path('pending.jsonl')
    if not os.path.exists(path):
        return True
    with open(path) as fh:
        lines = [ln for ln in fh.read().splitlines() if ln.strip()]
    while lines:
        msg = json.loads(lines[0])['message']
        if dry_run:
            print(f'DRY deliver to conductor:\n{msg}')
            ok = True
        else:
            try:
                ok, _ = cao.deliver(conductor_id, SENDER, msg)
            except (CaoError, OSError) as exc:      # OSError: CAO hangs, or hangs up
                store.log(f'deliver failed: {exc}')
                ok = False
        if not ok:
            break
        lines.pop(0)
        store.log('delivered a wake to the conductor')
        write_in_one_step(path, ''.join(ln + '\n' for ln in lines))
    return not lines


def queue_wake(store, message):
    with open(store.path('pending.jsonl'), 'a') as fh:
        fh.write(json.dumps({'at': utcnow().isoformat(), 'message': message}, ensure_ascii=False) + '\n')
        fh.flush()
        os.fsync(fh.fileno())


def due(alerts, key, now, renotify):
    prev = alerts.get(key)
    if not prev:
        return True
    return (now - parse_ts(prev['last_sent'])).total_seconds() >= renotify


# ---------------------------------------------------------------------------------------
def tick(cfg, store, dry_run=False):
    now = utcnow()
    wcfg = cfg['watch']
    renotify = wcfg['renotify_seconds']
    counters = store.read('counters.json', {'github_errors': 0, 'cao_errors': 0})
    alerts = store.read('alerts.json', {})
    team = read_team(cfg)
    lines, user_alerts, active = [], [], set()

    # 1. Armed pull requests, before anything that can fail ------------------------------
    keys, new = armed_stories(cfg, store, alerts, counters, now, renotify, dry_run)
    active.update(keys)
    for key, line, title, body in new:
        lines.append(line)
        user_alerts.append((key, title, body))

    # 2. Agent health -------------------------------------------------------------------
    cao = Cao(cfg)      # not before the gate was asked: a wrong setting makes it fail
    conductor_id = None
    if not team or not team.get('roles'):
        store.log('no state/team.json yet: run bin/devloop team up')
    else:
        roles = {r: v['id'] for r, v in team['roles'].items()}
        conductor_id = roles.get(TeamRole.CONDUCTOR)
        try:
            present = {t['id'] for t in cao.session_terminals(team['session'])}
            terminals, inbox_to, inbox_from = {}, {}, {}
            for role, tid in roles.items():
                terminals[tid] = cao.terminal(tid) if tid in present else None
                inbox_to[role] = cao.inbox(tid, limit=30) if tid in present else []
            if conductor_id in present:
                for role, tid in roles.items():
                    if role != TeamRole.CONDUCTOR:
                        inbox_from[role] = cao.inbox(conductor_id, limit=10, sender_id=tid)
            findings, snaps = evaluate(roles, terminals, inbox_to, inbox_from, last_action(cfg),
                                       store.read('agents.json', {}), now, wcfg)
            if not dry_run:
                store.write('agents.json', snaps)
            counters['cao_errors'] = 0
        except (CaoError, OSError) as exc:
            counters['cao_errors'] += 1
            findings = []
            store.log(f'CAO read failed ({counters["cao_errors"]}): {exc}')
            if counters['cao_errors'] >= 2:
                key = 'watch:cao_unreachable'
                active.add(key)
                if due(alerts, key, now, renotify):
                    user_alerts.append((key, '[devloop] devloop-pr-watch cannot reach the CAO server',
                                        f'devloop-pr-watch could not read the CAO server {counters["cao_errors"]} '
                                        f'times in a row ({getattr(exc, "status", exc)}). '
                                        'The agents cannot be checked or woken.'))
        for f in findings:
            key = f"health:{f['role']}:{f['kind']}"
            active.add(key)
            if not due(alerts, key, now, renotify):
                continue
            if f['route'] == 'user':
                user_alerts.append((key, '[devloop] the conductor needs attention',
                                    f"{f['role']} ({f['terminal']}) is `{f['kind']}`: {f['detail']}. "
                                    f"Open its window in session `{team['session']}`, or the CAO web UI, and check it. "
                                    f'devloop-pr-watch will not restart or replace it.{open_story_note(cfg)}'))
            else:
                lines.append(f"- HEALTH {f['role']} {f['terminal']} {f['kind']}: {f['detail']}")
                alerts[key] = {'first': alerts.get(key, {}).get('first', now.isoformat()), 'last_sent': now.isoformat()}

    # 3. GitHub -------------------------------------------------------------------------
    try:
        gh = GitHubApp(cfg)
        required = required_checks(cfg, gh)
        prev_all = store.read('github.json', {})
        cur_all = {}
        waits = {d.get('pr'): d.get('gate_wait') for d in open_stories(cfg).values() if d.get('pr')}
        for n in watched_prs(cfg, gh):
            cur = snapshot(gh, n, cfg, gh.bot_login, required)
            cur['gate_wait'] = waits.get(n)
            for e in diff(prev_all.get(str(n)), cur):
                lines.append(f"- GITHUB {e['kind']}: {e['detail']}")
            if cur['state'] == 'open' or cur['merged'] or str(n) in prev_all:
                cur_all[str(n)] = cur
        if not dry_run:
            store.write('github.json', cur_all)
        counters['github_errors'] = 0
    except (GitHubError, OSError, SystemExit) as exc:     # OSError: GitHub hangs, or hangs up
        counters['github_errors'] += 1
        store.log(f'GitHub poll failed ({counters["github_errors"]}): {exc}')
        if counters['github_errors'] >= wcfg['poll_error_limit']:
            key = 'watch:github_errors'
            active.add(key)
            if due(alerts, key, now, renotify):
                user_alerts.append((key, '[devloop] devloop-pr-watch cannot read GitHub',
                                    f"devloop-pr-watch failed to read GitHub {counters['github_errors']} times in "
                                    f'a row: {exc}'))

    # 4. Stories that stopped -----------------------------------------------------------
    keys, new = stopped_stories(cfg, open_stories(cfg), alerts)
    active.update(keys)
    user_alerts.extend(new)

    # 5. Deliver and alert --------------------------------------------------------------
    if lines and conductor_id:
        message = ('DEVLOOP WATCH ' + time_text(now) + '\n' + '\n'.join(lines) +
                   '\nHandle these per agents/playbooks/conductor.md "Watch messages". This message is from '
                   'devloop-pr-watch, not an agent: do not reply to it.')
        if dry_run:
            print(f'DRY wake:\n{message}')
        else:
            queue_wake(store, message)
    if conductor_id:
        flush_pending(cfg, store, cao, conductor_id, dry_run)
    for key, title, body, *link in user_alerts:
        if notify_user(cfg, store, title, body, dry_run, *link):       # else it is due again at the next tick
            alerts[key] = {'first': alerts.get(key, {}).get('first', now.isoformat()), 'last_sent': now.isoformat()}
    for key in list(alerts):
        if key not in active:
            store.log(f'RESOLVED {key}')
            del alerts[key]
    if not dry_run:
        store.write('alerts.json', alerts)
        store.write('counters.json', counters)
        with open(store.path('heartbeat'), 'w') as fh:
            fh.write(now.isoformat() + '\n')
    store.log(f"tick: wake_lines={len(lines)} user_alerts={len(user_alerts)} active={len(active)}"
              f"{' (dry run)' if dry_run else ''}")
    return lines, user_alerts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['run', 'once', 'test-notify'])
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()
    cfg = load()
    errors, _ = errors_and_empty(cfg, 'watch')
    if errors:
        sys.exit('configuration_error:\n' + '\n'.join(f'- {e}' for e in errors))
    store = Store(cfg, 'devloop-pr-watch')
    if args.cmd == 'test-notify':
        notify_user(cfg, store, '[devloop] devloop-pr-watch test alert',
                    'This is a test of the direct alert channel. Close this issue when you have seen it.')
        print('sent; see state/devloop-pr-watch/log.md')
        return
    interval = cfg['watch']['interval_seconds']
    if args.cmd == 'once' and args.dry_run:
        # A dry run reads everything and changes nothing, so it may run next to the loop.
        lines, alerts = tick(cfg, store, dry_run=True)
        print(f'dry tick done: {len(lines)} wake line(s), {len(alerts)} user alert(s)')
        return
    if old := old_pr_watch(cfg):
        sys.exit(old)
    lock = open(store.path('watch.lock'), 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit('another devloop-pr-watch is already running (state/devloop-pr-watch/watch.lock)')
    lock.write(str(os.getpid()))
    lock.flush()
    if args.cmd == 'once':
        lines, alerts = tick(cfg, store, args.dry_run)
        print(f'tick done: {len(lines)} wake line(s), {len(alerts)} user alert(s)')
        return
    store.log(f'devloop-pr-watch started, interval {interval}s')
    while True:
        try:
            tick(cfg, store, args.dry_run)
        except Exception as exc:  # noqa: BLE001 - one bad tick must not end the loop
            store.log(f'tick crashed: {type(exc).__name__}: {exc}')
        time.sleep(interval)
