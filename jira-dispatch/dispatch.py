#!/usr/bin/env python3
"""jira-dispatch: hands the next delegated Story to the conductor. Zero model tokens. Every
interval (30 s by default) it looks whether the team is free and, if so, whether the AI project
has a Story in Ready; it then writes a claim, checks the Story once more and puts one message
into the running conductor's inbox.

  dispatch.py run               loop forever (systemd runs this); takes nothing while
                                jira_dispatch.enabled is false, and notices when you change it
  dispatch.py once [--dry-run]  one pass; --dry-run works while disabled, claims and sends nothing
  dispatch.py check             compare this install's settings with the real Jira project (read-only)
  dispatch.py status            claims and open Stories on this machine
  dispatch.py release --story KEY   forget a claim that never became work, so it can be taken again

It only reads Jira. It never moves or edits a work item, never looks at the person's project,
and never starts, restarts or deletes an agent. Statuses change when the conductor has opened
its own record of the Story; CAO confirming a message does not count as a start.

What it will not do: start a second Story while one is open here (a Blocked one and one waiting
for a check after the merge are open), take a Delegation ID twice, pick between two Ready
Stories with the same Delegation ID, or take a Story that already has a branch or pull request.
Each of these alerts the user once and leaves the Story where it is.
"""
import argparse
import fcntl
import os
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'bin'))
sys.path.insert(0, HERE)
from workplace import FIELD_KEYS, STATUS_KEYS, dotted, load, problems, require_valid  # noqa: E402
from alerts import Store, notify_user  # noqa: E402
from cao_api import Cao, CaoError  # noqa: E402
from gh_app import GitHubApp  # noqa: E402
from dispatch_store import Claims, Refused, has_record, open_stories  # noqa: E402
from jira_client import Jira, JiraError  # noqa: E402
import delivery  # noqa: E402


def age_seconds(stamp):
    at = datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - at).total_seconds()


class Alerts:
    """Each problem reaches the user once, and again only after it went away and came back."""

    def __init__(self, cfg, store, dry_run, notify=notify_user):
        self.cfg, self.store, self.dry_run, self.notify = cfg, store, dry_run, notify
        self.sent, self.seen = store.read('alerts.json', {}), set()

    def raise_(self, key, title, body):
        self.seen.add(key)
        if key in self.sent:
            return
        self.notify(self.cfg, self.store, f'[devloop] {title}', body, self.dry_run)
        if not self.dry_run:
            self.sent[key] = datetime.now(timezone.utc).isoformat()
            self.store.write('alerts.json', self.sent)

    def settle(self, prefix):
        """Forget alerts of this kind that the pass just finished did not raise again."""
        gone = [k for k in self.sent if k.startswith(prefix) and k not in self.seen]
        for key in gone:
            del self.sent[key]
        if gone and not self.dry_run:
            self.store.log(f"RESOLVED {', '.join(gone)}")
            self.store.write('alerts.json', self.sent)


def existing_work(gh, key):
    """A branch or pull request of an earlier run of this Story, or None."""
    refs = gh.get(f'git/matching-refs/heads/story/{key}-')
    if refs:
        return 'branch ' + refs[0]['ref'].split('refs/heads/', 1)[-1]
    for pr in gh.get('pulls?state=all&per_page=100'):
        if pr['head']['ref'].startswith(f'story/{key}-'):
            return f"pull request #{pr['number']}"
    return None


def settle_claim(cfg, claims, claim, jira, cao, alerts, log, dry_run, off):
    """A claim without a Story record holds the place: find out how far it got."""
    key = claim['story']
    tid = delivery.conductor_id(cfg, cao)
    if not tid:
        alerts.raise_('team:down', 'a Story waits, but the conductor is not running',
                      f'{key} is claimed and cannot be handed over. Start the team, or check its session.')
        return f'WAITING {key}: the conductor is not running'
    if claim['state'] == 'delivered':
        limit = cfg['jira_dispatch'].get('accept_timeout_seconds', 900)
        if age_seconds(claim['updated_at']) >= limit:
            alerts.raise_(f'accept:{key}', f'the conductor has not started {key}',
                          f'{key} was delivered {int(age_seconds(claim["updated_at"]) // 60)} min ago and has no '
                          f'Story record. Look at the conductor; if it never saw the message, run '
                          f'`jira-dispatch/dispatch.py release --story {key}`.')
        return f'DELIVERED {key}: waiting for the conductor to open it'
    if delivery.arrived(cao, tid, claim):
        if not dry_run:
            with claims.locked():
                claims.put(key, claim['story_id'], claim['delegation_id'], 'delivered')
        return f'DELIVERED {key}: the answer was lost, the message is there'
    ready = cfg['jira']['statuses']['ready'].lower()
    seen = jira.story(key)
    if seen['status'].lower() != ready:
        if not dry_run:
            with claims.locked():
                claims.drop(key)
        return f"DROPPED {key}: never delivered, and Jira now says {seen['status']}"
    if off:
        return f'PAUSED {key}: claimed, not sent'
    if dry_run:
        return f'WOULD send {key} again'
    return send(cfg, claims, claim, cao, tid, log)


def send(cfg, claims, claim, cao, tid, log):
    key = claim['story']
    with claims.locked():
        claim = claims.put(key, claim['story_id'], claim['delegation_id'], 'sending',
                           attempts=claim['attempts'] + 1)
    try:
        ok = delivery.send(cao, tid, cfg['jira']['project'], claim)
    except CaoError as exc:
        ok = False
        log(f'send {key} failed: {exc}')
    if not ok:
        return f'UNCONFIRMED {key}: looked up again on the next pass'
    with claims.locked():
        claims.put(key, claim['story_id'], claim['delegation_id'], 'delivered')
    return f'DISPATCHED {key}'


def pick(cfg, claims, jira, gh, alerts):
    """The first Ready Story that may start, with the reasons for every one passed over."""
    need_id = cfg['jira'].get('require_delegation')
    ready, skipped = jira.ready_stories(), []
    ids = [s['delegation_id'] for s in ready if s['delegation_id']]
    for s in ready:
        key, did, why = s['key'], s['delegation_id'], None
        taken = claims.by_delegation(did)
        if need_id and not did:
            why = 'it has no Delegation ID, so it was not delegated through the Jira rule'
        elif ids.count(did) > 1:
            same = ', '.join(x['key'] for x in ready if x['delegation_id'] == did)
            why = f'{same} share Delegation ID {did}; keep the one the original Story names in Agent Key'
        elif has_record(cfg, key):
            why = 'it already ran on this machine; new work needs a new Story'
        elif taken and taken['story'] != key:
            why = f"Delegation ID {did} already ran as {taken['story']}"
        else:
            todo = cfg['jira']['statuses']['todo'].lower()
            others = [x['key'] for x in (jira.same_delegation(did) if did else [])
                      if x['key'] != key and x['status'].lower() != todo]
            if others:
                why = f"Delegation ID {did} is also on {', '.join(others)}, which is past To Do"
            else:
                work = existing_work(gh, key)
                if work:
                    why = f'GitHub already has {work} for it; recover that run instead of starting over'
        if not why:
            return s, skipped
        skipped.append(f'SKIP {key}: {why}')
        alerts.raise_(f'story:{key}', f'{key} was not started', f'{key} stays in Ready: {why}.')
    return None, skipped


def tick(cfg, store, jira, cao, gh, dry_run=False, notify=notify_user):
    """One pass. Returns the lines that say what happened; the last one is the outcome."""
    alerts = Alerts(cfg, store, dry_run, notify)
    claims = Claims(cfg)
    waiting = claims.outstanding()
    off = bool(cfg.get('paused')) or not (cfg['jira_dispatch'].get('enabled') or dry_run)
    if waiting:
        line = settle_claim(cfg, claims, waiting[0], jira, cao, alerts, store.log, dry_run, off)
        alerts.settle('team:')
        return [line]
    alerts.settle('accept:')
    busy = open_stories(cfg)
    if busy:
        return [f"BUSY {', '.join(busy)}"]
    if off:
        return ['PAUSED no new Story is taken']
    story, lines = pick(cfg, claims, jira, gh, alerts)
    alerts.settle('story:')
    if not story:
        return lines + ['IDLE nothing to start in Ready']
    # One with a record here is closed (nothing is open at this point): given up and still Blocked in
    # Jira, or just finished while the search index lags. It holds nobody up.
    unknown = [s['key'] for s in jira.active_stories() if not has_record(cfg, s['key'])]
    if unknown:
        alerts.raise_('jira:active', 'Jira shows a running Story this machine does not know',
                      f"{', '.join(unknown)} is past Ready in Jira, but there is no record of it here. "
                      'No new Story starts until that run is recovered or its status is put right.')
        return lines + [f"HELD {story['key']}: Jira also shows {', '.join(unknown)} as running"]
    alerts.settle('jira:')
    tid = delivery.conductor_id(cfg, cao)
    if not tid:
        alerts.raise_('team:down', 'a Story waits, but the conductor is not running',
                      f"{story['key']} is in Ready and cannot be handed over. Start the team, or check its session.")
        return lines + [f"HELD {story['key']}: the conductor is not running"]
    alerts.settle('team:')
    if dry_run:
        return lines + [f"WOULD dispatch {story['key']} delegation_id={story['delegation_id'] or '-'}"]
    # The search index can lag: read the Story itself once more before taking it.
    fresh = jira.story(story['key'])
    if fresh['status'].lower() != cfg['jira']['statuses']['ready'].lower() \
            or fresh['delegation_id'] != story['delegation_id']:
        return lines + [f"CHANGED {story['key']}: looked at again on the next pass"]
    try:
        with claims.locked():
            claims.check(fresh['key'], fresh['id'], fresh['delegation_id'])
            claim = claims.put(fresh['key'], fresh['id'], fresh['delegation_id'], 'sending')
    except Refused as exc:
        return lines + [f'REFUSED {exc}']
    return lines + [send(cfg, claims, claim, cao, tid, store.log)]


def guarded_tick(cfg, store, dry_run=False):
    """tick() with the real services; repeated read errors reach the user. Returns (lines, wait)."""
    counters = store.read('counters.json', {'errors': 0})
    wait = 0
    try:
        lines = tick(cfg, store, Jira(cfg), Cao(cfg), GitHubApp(cfg), dry_run)
        counters['errors'] = 0
        Alerts(cfg, store, dry_run).settle('errors')
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - counted, and shown to the user below
        counters['errors'] += 1
        lines, wait = [f'FAILED ({counters["errors"]}): {exc}'], getattr(exc, 'retry_after', None) or 0
        if counters['errors'] >= cfg['jira_dispatch'].get('poll_error_limit', 5):
            Alerts(cfg, store, dry_run).raise_(
                'errors', 'jira-dispatch cannot work',
                f'{counters["errors"]} passes in a row failed: {str(exc)[:200]}. No Story is picked up; '
                'a running Story is not affected.')
    if not dry_run:
        store.write('counters.json', counters)
    return lines, wait


def check_setup(cfg, jira):
    """This install's names and ids against the real project. [(ok, line)]"""
    conf, out = cfg['jira'], []
    types = jira.work_types()
    for key, wanted in (('story_type', STATUS_KEYS), ('task_type', ('todo', 'in_progress', 'review', 'done')),
                        ('bug_type', ('todo', 'in_progress', 'review', 'done'))):
        name = conf[key]
        if name not in types:
            out.append((False, f"jira.{key}: {conf['project']} has no work type {name!r}; it has {sorted(types)}"))
            continue
        missing = [conf['statuses'][k] for k in wanted if conf['statuses'][k] not in types[name]]
        out.append((not missing, f'{name}: ' + (f'no status {missing}; it has {types[name]}' if missing
                                               else f'{len(wanted)} statuses present')))
    links = jira.link_types()
    out.append((conf['link_type'] in links, f"link type {conf['link_type']!r}"
                + ('' if conf['link_type'] in links else f' not found; the site has {links}')))
    names = jira.fields()
    for key in FIELD_KEYS:
        fid, label = dotted(cfg, f'jira.fields.{key}'), key.replace('_', ' ')
        same = sorted(i for i, n in names.items() if n.lower() == label)
        if fid:
            out.append((fid in names, f'jira.fields.{key} = {fid} ({names.get(fid, "no such field")})'))
        else:
            out.append((not (key == 'delegation_id' and conf.get('require_delegation')),
                        f'jira.fields.{key} is empty; fields with that name: {same or "none"}'))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['run', 'once', 'check', 'status', 'release'])
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--story')
    args = ap.parse_args()
    cfg = load()
    store = Store(cfg, 'dispatch')
    if args.cmd == 'status':
        for c in Claims(cfg).all():
            print(f"CLAIM {c['story']} delegation_id={c['delegation_id'] or '-'} state={c['state']} "
                  f"claimed_at={c['claimed_at']} attempts={c['attempts']}")
        for key, data in open_stories(cfg).items():
            stopped = f" blocked={data['blocked']['reason']}" if data.get('blocked') else ''
            print(f"OPEN {key} state={data['state']}{stopped}")
        return
    if args.cmd == 'release':
        if not args.story:
            sys.exit('release needs --story KEY')
        claims = Claims(cfg)
        try:
            with claims.locked():
                print(f"RELEASED {args.story}" if claims.drop(args.story) else f'NO_CLAIM {args.story}')
        except Refused as exc:
            sys.exit(f'REFUSED {exc}')
        return
    require_valid(cfg)
    if args.cmd == 'check':
        try:
            rows = check_setup(cfg, Jira(cfg))
        except JiraError as exc:
            sys.exit(f'FAILED {exc}')
        for ok, line in rows:
            print(('OK   ' if ok else 'WRONG ') + line)
        sys.exit(0 if all(ok for ok, _ in rows) else 1)
    if args.cmd == 'once' and args.dry_run:
        print('\n'.join(guarded_tick(cfg, store, dry_run=True)[0]))
        return
    lock = open(store.path('dispatch.lock'), 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit('another jira-dispatch is already running (state/dispatch/dispatch.lock)')
    if args.cmd == 'once':
        print('\n'.join(guarded_tick(cfg, store)[0]))
        return
    store.log('jira-dispatch started')
    last = None
    while True:
        wait = 0
        try:
            cfg = load()   # read again each time, so switching it off takes effect without a restart
            errors, _ = problems(cfg)
            lines, wait = (['CONFIG ' + '; '.join(errors)], 0) if errors else guarded_tick(cfg, store)
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - one bad pass must not end the loop
            lines = [f'CRASHED {type(exc).__name__}: {exc}']
        if lines != last:   # 30 s passes: log changes, not every pass
            store.log(' / '.join(lines))
            last = lines
        with open(store.path('heartbeat'), 'w') as fh:
            fh.write(datetime.now(timezone.utc).isoformat() + '\n')
        time.sleep(max(int(cfg['jira_dispatch'].get('interval_seconds', 30)), wait))


if __name__ == '__main__':
    main()
