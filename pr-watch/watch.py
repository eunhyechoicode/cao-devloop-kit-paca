#!/usr/bin/env python3
"""pr-watch: the kit's only poll. Zero model tokens. Every interval (5 min by default) it

  1. reads GitHub for the Story pull requests (read-only, as the App),
  2. reads every team agent's status, output counter and inbox from the CAO server,
  3. wakes the conductor with one message when something real happened, and
  4. alerts you directly when the conductor itself is in trouble, or when pr-watch cannot
     reach GitHub or CAO several times in a row.

  watch.py run [--dry-run]     loop forever (systemd runs this)
  watch.py once [--dry-run]    one tick, then exit; --dry-run delivers and notifies nothing
  watch.py test-notify         send one test alert through every configured user channel

It never creates, restarts or deletes an agent, and never writes to GitHub except the alert
issue. Repeated findings are sent once, then again only every renotify_seconds while they last.
Wakes are written ahead to state/watch/pending.jsonl and removed only after CAO confirms them,
so a restart can repeat a wake but never lose one.
"""
import argparse
import fcntl
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'bin'))
sys.path.insert(0, HERE)
from workplace import load  # noqa: E402
from cao_api import Cao, CaoError  # noqa: E402
from gh_app import GitHubApp, GitHubError  # noqa: E402
from leak_check import scan_text  # noqa: E402
import health  # noqa: E402
import github_poll  # noqa: E402

SENDER = 'devloop-watch'


def utcnow():
    return datetime.now(timezone.utc)


class Store:
    def __init__(self, cfg):
        self.dir = os.path.join(cfg['state_dir'], 'watch')
        os.makedirs(self.dir, exist_ok=True)

    def path(self, name):
        return os.path.join(self.dir, name)

    def read(self, name, default):
        try:
            with open(self.path(name)) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return default

    def write(self, name, data):
        tmp = self.path(name) + '.tmp'
        with open(tmp, 'w') as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path(name))

    def log(self, line):
        with open(self.path('log.md'), 'a') as fh:
            fh.write(f"- {utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC {line}\n")


# ---------------------------------------------------------------------------------------
def read_team(cfg):
    try:
        with open(os.path.join(cfg['state_dir'], 'team.json')) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def watched_prs(cfg, gh):
    """Open PRs recorded by the conductor, plus the owner's open story/* PRs it has not recorded."""
    numbers = set()
    sdir = os.path.join(cfg['state_dir'], 'stories')
    if os.path.isdir(sdir):
        for name in os.listdir(sdir):
            if name.endswith('.json'):
                try:
                    with open(os.path.join(sdir, name)) as fh:
                        story = json.load(fh)
                except (OSError, ValueError):
                    continue
                if story.get('pr') and story.get('state') == 'pr':
                    numbers.add(int(story['pr']))
    for pr in gh.get('pulls?state=open&per_page=50'):
        if (pr.get('user') or {}).get('login') == cfg['owner_login'] and pr['head']['ref'].startswith('story/'):
            numbers.add(int(pr['number']))
    return sorted(numbers)


def required_checks(cfg, gh):
    try:
        branch = gh.get(f"branches/{cfg['base_branch']}")
        ctx = ((branch.get('protection') or {}).get('required_status_checks') or {}).get('contexts') or []
        if ctx:
            return ctx
    except GitHubError:
        pass
    checks = cfg.get('checks', {})
    return [checks[k] for k in ('ci', 'codex', 'final') if checks.get(k)]


def last_action(cfg):
    path = os.path.join(cfg['state_dir'], 'conductor-last-action')
    try:
        with open(path) as fh:
            return health.parse_ts(fh.read().strip())
    except OSError:
        return None


# ---------------------------------------------------------------------------------------
def notify_user(cfg, store, title, body, dry_run=False):
    """Alert the human directly: an issue by the App that @-mentions the owner (GitHub sends the
    notification), plus an optional webhook and an optional command."""
    text = f"@{cfg['owner_login']} {body}"
    if scan_text(text):
        text = f"@{cfg['owner_login']} {title} (details withheld by the leak check; see pr-watch log.md)"
    if dry_run:
        print(f'DRY notify_user: {title}: {text[:200]}')
        return
    sent = []
    try:
        gh = GitHubApp(cfg)
        body_file = store.path('notify-body.md')
        with open(body_file, 'w') as fh:
            fh.write(text + '\n')
        res = subprocess.run([sys.executable, os.path.join(cfg['kit'], 'bin', 'gh_app.py'), 'issue',
                              '--title', title, '--body-file', body_file], capture_output=True, text=True)
        sent.append('github' if res.returncode == 0 else f"github_failed:{(res.stderr or res.stdout).strip()[:120]}")
        del gh
    except SystemExit as exc:
        sent.append(f'github_failed:{exc}')
    hook_env = cfg.get('watch', {}).get('notify_webhook_env') or ''
    url = os.environ.get(hook_env) if hook_env else None
    if url:
        try:
            req = urllib.request.Request(url, data=json.dumps({'text': f'{title}\n{text}'}).encode(),
                                         headers={'Content-Type': 'application/json'}, method='POST')
            urllib.request.urlopen(req, timeout=15).read()
            sent.append('webhook')
        except Exception as exc:  # noqa: BLE001 - any failure is just logged
            sent.append(f'webhook_failed:{type(exc).__name__}')
    cmd = cfg.get('watch', {}).get('notify_command')
    if cmd:
        res = subprocess.run(cmd, shell=True, input=f'{title}\n{text}\n', text=True, capture_output=True)
        sent.append('command' if res.returncode == 0 else f'command_failed:{res.returncode}')
    store.log(f'USER_ALERT {title} -> {", ".join(sent)}')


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
            except CaoError as exc:
                store.log(f'deliver failed: {exc}')
                ok = False
        if not ok:
            break
        lines.pop(0)
        store.log('delivered a wake to the conductor')
        with open(path + '.tmp', 'w') as fh:
            fh.write(''.join(ln + '\n' for ln in lines))
        os.replace(path + '.tmp', path)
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
    return (now - health.parse_ts(prev['last_sent'])).total_seconds() >= renotify


# ---------------------------------------------------------------------------------------
def tick(cfg, store, dry_run=False):
    now = utcnow()
    wcfg = cfg.get('watch', {})
    renotify = wcfg.get('renotify_seconds', 1800)
    counters = store.read('counters.json', {'github_errors': 0, 'cao_errors': 0})
    alerts = store.read('alerts.json', {})
    team = read_team(cfg)
    lines, user_alerts, active = [], [], set()
    cao = Cao(cfg)

    # 1. Agent health -------------------------------------------------------------------
    conductor_id = None
    if not team or not team.get('roles'):
        store.log('no state/team.json yet: run bin/team.py up')
    else:
        roles = {r: v['id'] for r, v in team['roles'].items()}
        conductor_id = roles.get('conductor')
        try:
            present = {t['id'] for t in cao.session_terminals(team['session'])}
            terminals, inbox_to, inbox_from = {}, {}, {}
            for role, tid in roles.items():
                terminals[tid] = cao.terminal(tid) if tid in present else None
                inbox_to[role] = cao.inbox(tid, limit=30) if tid in present else []
            if conductor_id in present:
                for role, tid in roles.items():
                    if role != 'conductor':
                        inbox_from[role] = cao.inbox(conductor_id, limit=10, sender_id=tid)
            findings, snaps = health.evaluate(roles, terminals, inbox_to, inbox_from, last_action(cfg),
                                              store.read('agents.json', {}), now, wcfg)
            if not dry_run:
                store.write('agents.json', snaps)
            counters['cao_errors'] = 0
        except CaoError as exc:
            counters['cao_errors'] += 1
            findings = []
            store.log(f'CAO read failed ({counters["cao_errors"]}): {exc}')
            if counters['cao_errors'] >= 2:
                key = 'watch:cao_unreachable'
                active.add(key)
                if due(alerts, key, now, renotify):
                    user_alerts.append((key, '[devloop] pr-watch cannot reach the CAO server',
                                        f'pr-watch could not read the CAO server {counters["cao_errors"]} times in a row '
                                        f'({exc.status}). The agents cannot be checked or woken.'))
        for f in findings:
            key = f"health:{f['role']}:{f['kind']}"
            active.add(key)
            if not due(alerts, key, now, renotify):
                continue
            if f['route'] == 'user':
                user_alerts.append((key, '[devloop] the conductor needs attention',
                                    f"The conductor ({f['terminal']}) is `{f['kind']}`: {f['detail']}. "
                                    f"Open its window in session `{team['session']}`, or the CAO web UI, and check it. "
                                    f'pr-watch will not restart or replace it.'))
            else:
                lines.append(f"- HEALTH {f['role']} {f['terminal']} {f['kind']}: {f['detail']}")
                alerts[key] = {'first': alerts.get(key, {}).get('first', now.isoformat()), 'last_sent': now.isoformat()}

    # 2. GitHub -------------------------------------------------------------------------
    try:
        gh = GitHubApp(cfg)
        required = required_checks(cfg, gh)
        prev_all = store.read('github.json', {})
        cur_all = {}
        for n in watched_prs(cfg, gh):
            cur = github_poll.snapshot(gh, n, cfg['owner_login'], gh.bot_login, required)
            for e in github_poll.diff(prev_all.get(str(n)), cur):
                lines.append(f"- GITHUB {e['kind']}: {e['detail']}")
            if cur['state'] == 'open' or cur['merged'] or str(n) in prev_all:
                cur_all[str(n)] = cur
        if not dry_run:
            store.write('github.json', cur_all)
        counters['github_errors'] = 0
    except (GitHubError, SystemExit) as exc:
        counters['github_errors'] += 1
        store.log(f'GitHub poll failed ({counters["github_errors"]}): {exc}')
        if counters['github_errors'] >= wcfg.get('poll_error_limit', 5):
            key = 'watch:github_errors'
            active.add(key)
            if due(alerts, key, now, renotify):
                user_alerts.append((key, '[devloop] pr-watch cannot read GitHub',
                                    f"pr-watch failed to read GitHub {counters['github_errors']} times in a row: {exc}"))

    # 3. Deliver and alert --------------------------------------------------------------
    if lines and conductor_id:
        message = ('DEVLOOP WATCH ' + now.strftime('%Y-%m-%dT%H:%M:%SZ') + '\n' + '\n'.join(lines) +
                   '\nHandle these per playbooks/conductor.md "Watch messages". This message is from '
                   'pr-watch, not an agent: do not reply to it.')
        if dry_run:
            print(f'DRY wake:\n{message}')
        else:
            queue_wake(store, message)
    if conductor_id:
        flush_pending(cfg, store, cao, conductor_id, dry_run)
    for key, title, body in user_alerts:
        notify_user(cfg, store, title, body, dry_run)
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
    store = Store(cfg)
    if args.cmd == 'test-notify':
        notify_user(cfg, store, '[devloop] pr-watch test alert',
                    'This is a test of the direct alert channel. Close this issue when you have seen it.')
        print('sent; see state/watch/log.md')
        return
    interval = int(cfg.get('watch', {}).get('interval_seconds', 300))
    if args.cmd == 'once' and args.dry_run:
        # A dry run reads everything and changes nothing, so it may run next to the loop.
        lines, alerts = tick(cfg, store, dry_run=True)
        print(f'dry tick done: {len(lines)} wake line(s), {len(alerts)} user alert(s)')
        return
    lock = open(store.path('watch.lock'), 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit('another pr-watch is already running (state/watch/watch.lock)')
    lock.write(str(os.getpid()))
    lock.flush()
    if args.cmd == 'once':
        lines, alerts = tick(cfg, store, args.dry_run)
        print(f'tick done: {len(lines)} wake line(s), {len(alerts)} user alert(s)')
        return
    store.log(f'pr-watch started, interval {interval}s')
    while True:
        try:
            tick(cfg, store, args.dry_run)
        except Exception as exc:  # noqa: BLE001 - one bad tick must not end the loop
            store.log(f'tick crashed: {type(exc).__name__}: {exc}')
        time.sleep(interval)


if __name__ == '__main__':
    main()
