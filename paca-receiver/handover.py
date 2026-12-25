"""Tells the conductor that runs what the board has for it, each thing once: one message in its CAO inbox. That is
an answer, a stop or its end for a Story that it works on (notices.py), or the next Story (choose.py). Library only.

look() is one pass, and receiver.py says when. What was sent without an answer of CAO is settled first. Then the
board is read for the open Stories, and at last the Story that choose() names is handed over; a claim that has no
record yet holds the one free place. While the kit is paused only a stop is told.

Once: the claim is written as `sending` before the message goes out, and as `delivered` when CAO says that it has it.
When the answer was lost, or the receiver stopped in between, the next pass looks for the claim's id in the inbox.
The message is there: it was delivered. It is not: the claim is dropped, and the board decides again. A Story that
was delivered is never sent again; when the conductor does not open it in time, the user is told. A notice goes the
same way. It is kept until the board or the record no longer shows what it is about: after that it would be new.

The user is told of a cause once, and again only when it was gone meanwhile (state/paca-receiver/alerts.json).
An alert that no channel took is sent again at the next pass.

Not seen in a trial, but read in CAO's source, so assumed here:
- CAO stores a message before it tries to deliver it, and keeps it while the conductor is busy and for 14 days. So
  a message that is not in the inbox when CAO answers a later question never arrived.
- `delivery` is `failed` in CAO's answer when nothing was typed and CAO will not try again: the Story may be handed
  over anew. Any other answer without success may have reached the conductor, and so may a message that the inbox
  shows as failed: neither is sent again.
- `GET /sessions/<name>` gives {"session": {"status"}, "terminals": [{"id", "status"}]}. It is 404 when the session
  is gone, also while CAO still lists its old terminals (after a restart of the machine), and `terminated` when only
  a terminal that failed to start is left of it. The conductor runs when neither is so and its own status is not
  `error`; while it works, asks a person or is `unknown`, the message waits in its inbox.
Two events of Paca for the same change lead to one read or to two. The second one finds the claim or the record.
"""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
from alerts import notify_user, read_team, utcnow  # noqa: E402
from cao_api import Cao, CaoError  # noqa: E402
from gh_app import GitHubApp  # noqa: E402
from paca_api import Paca  # noqa: E402
from story_store import Claims, open_stories  # noqa: E402
from workplace import load  # noqa: E402
from choose import choose  # noqa: E402
from notices import notice  # noqa: E402

SENDER = 'devloop-receiver'
FAILURES = 3      # passes that failed in a row, before the user is told


class Failed(RuntimeError):
    """Nothing could be handed over; the message says why."""


class Alerts:
    def __init__(self, cfg, store, notify):
        self.cfg, self.store, self.notify = cfg, store, notify
        self.sent, self.seen = store.read('alerts.json', {}), set()

    def tell(self, key, title, body):
        self.seen.add(key)
        if key not in self.sent and self.notify(self.cfg, self.store, f'[devloop] {title}', body):
            self.sent[key] = utcnow().isoformat()
            self.store.write('alerts.json', self.sent)

    def keep(self, prefix):
        """This pass does not say whether these causes are gone."""
        self.seen.update(key for key in self.sent if key.startswith(prefix))

    def settle(self):
        """At the end of a pass: the causes that it did not see are gone."""
        if set(self.sent) - self.seen:
            self.sent = {key: at for key, at in self.sent.items() if key in self.seen}
            self.store.write('alerts.json', self.sent)


def look(cfg, store, notify=notify_user):
    """One pass with the real services. A failure is logged and counted, and the user is told when it lasts."""
    alerts, failures = Alerts(cfg, store, notify), store.read('failures.json', 0)
    try:
        one_pass(cfg, store, Paca(cfg), GitHubApp(cfg), Cao(cfg), alerts)
        alerts.settle()
        failures = 0
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - SystemExit: GitHubApp without its settings
        failures += 1
        store.log(f'the pass failed ({failures} in a row): {exc}')
        if failures >= FAILURES:
            alerts.tell('failing', 'no Story can be handed over',
                        f'{failures} reads in a row failed: {str(exc)[:200]}. No new Story starts, and '
                        'the conductor may not hear of an answer or a stop on the board.')
    store.write('failures.json', failures)


def one_pass(cfg, store, paca, gh, cao, alerts):
    claims = Claims(cfg)
    for claim in claims.given() + [row for row in claims.notices() if row['state'] == 'sending']:
        settle(cfg, store, claims, claim, cao, alerts)
    tell(cfg, store, claims, paca, cao, alerts)
    if paused(cfg, store):
        return alerts.keep('')
    choice = choose(cfg, paca, gh)
    if choice.problem:
        raise Failed(choice.problem)
    for story in choice.passed:
        if story.person:
            alerts.tell(f'story:{story.key}:{story.why}', f'{story.key} was not started',
                        f'{story.key} stays where it is on the board: {story.why}.')
        else:   # while it only waits, nobody looked whether an earlier reason still holds
            alerts.keep(f'story:{story.key}:')
    if not choice.story:
        return store.log('no Story to hand over')
    key, story_id = choice.story['key'], choice.story['id']
    terminal = conductor(cfg, store, cao, alerts, key)
    if not terminal:
        return
    with claims.locked():
        claims.check(key, story_id)   # story.py open may have run since the list was read: then this pass ends here
        if paused(cfg, store):        # and so may the pause have begun
            return
        claim = claims.put(key, story_id, 'sending')
    send(store, claims, claim, terminal, cao, f'DEVLOOP DISPATCH story={key}',
         'Read the Story on the board and run story.py open for it')


def tell(cfg, store, claims, paca, cao, alerts):
    """Sends the notice that each open Story has now, if it has one that was not sent."""
    stories = open_stories(cfg)
    found = {key: notice(cfg, data, paca) for key, data in stories.items()}
    with claims.locked():
        for row in claims.notices():
            if not found.get(row['story']) or found[row['story']].about != row['about']:
                claims.drop(row['story'], row['about'])
    sent = [row['story'] for row in claims.notices()]
    for key, new in found.items():
        if not new or key in sent:
            continue
        terminal = conductor(cfg, store, cao, alerts, key)
        if not terminal or new.waits and paused(cfg, store):
            continue
        with claims.locked():
            claim = claims.put(key, stories[key].get('story_id'), 'sending', new.about)
        send(store, claims, claim, terminal, cao, new.first, new.rest)


def send(store, claims, claim, terminal, cao, first, rest):
    """Sends the message of a claim that was just written. Its last line says who writes."""
    ok, answer = cao.deliver(terminal, SENDER, f"{first}\nclaim={claim['claim']}\n{rest}; this message is from the "
                             'receiver (paca-receiver), not from an agent, so do not reply to it.')
    with claims.locked():
        if ok:
            claims.delivered(claim)
        elif isinstance(answer, dict) and answer.get('delivery') == 'failed':
            claims.drop(claim['story'], claim.get('about'))
    if not ok:
        raise Failed(f"CAO did not deliver the message for {claim['story']}")
    store.log(f"sent: {first} claim={claim['claim']}")


def paused(cfg, store):
    if load(cfg['kit']).get('paused'):   # read from the file each time, so that it needs no restart
        store.log('the kit is paused: nothing is handed over')
        return True


def settle(cfg, store, claims, claim, cao, alerts):
    """Settles a notice, or a claim without a record: it is given up when its message never arrived. Else the notice
    is told, and the claim holds the place, so that choose() gives no Story."""
    key = claim['story']
    if claim['state'] == 'sending':
        terminal = conductor(cfg, store, cao, alerts, key)
        if not terminal:
            return
        arrived = any(f"claim={claim['claim']}" in m['message'].splitlines()
                      for m in cao.inbox(terminal, limit=50, sender_id=SENDER))
        with claims.locked():
            claims.delivered(claim) if arrived else claims.drop(key, claim.get('about'))
        store.log(f"{key}: the message of claim={claim['claim']} {'is there' if arrived else 'never arrived'}")
        return
    waits = utcnow() - datetime.strptime(claim['updated_at'], '%Y-%m-%dT%H:%M:%S%z')
    if waits.total_seconds() >= cfg['paca_receiver']['open_within_seconds']:
        alerts.tell(f"open:{claim['claim']}", f'the conductor has not opened {key}',
                    f"{key} was handed to the conductor at {claim['updated_at']} and has no record yet. No other "
                    'Story starts until it has one. Look at the conductor. If it never saw the message, tell it to '
                    f'start {key}.')
    store.log(f'{key} was handed over and is not open yet')


def conductor(cfg, store, cao, alerts, key):
    """The terminal of the conductor. None when it does not run, and then the user is told that `key` waits."""
    team = read_team(cfg) or {}
    terminal = ((team.get('roles') or {}).get('conductor') or {}).get('id')
    try:
        found = cao.get(f"/sessions/{team['session']}") if terminal else None
    except CaoError as exc:
        if exc.status != 404:
            raise
        found = None
    if found and found['session']['status'] != 'terminated' and any(
            t['id'] == terminal and t['status'] != 'error' for t in found['terminals']):
        return terminal
    store.log(f'{key} waits: the conductor is not running')
    alerts.tell('team', 'a Story waits, but the conductor is not running',
                f'{key} cannot be handed over. Start the team, or check its session.')
    return None
