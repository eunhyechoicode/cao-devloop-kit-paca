"""Tells the conductor that runs what the board has for it, each thing once: one message in its CAO inbox. That is
an answer, a stop or its end for a Story that it works on (notices.py), or the next Story (choose.py). Library only.

read_board_and_hand_over() is one pass, and board_reader.py says when.
What was sent without an answer of CAO is settled first. Then the
board is read for the open Stories, and at last the Story that choose() names is handed over; a claim that has no
record yet holds the one free place. While the kit is paused only a stop is told.

Once: the claim is written as `sending` before the message goes out, and as `delivered` when CAO says that it has it.
When the answer was lost, or the receiver stopped in between, the next pass looks for the claim's id in the inbox.
The message is there: it was delivered. It is not: the claim is dropped, and the board decides again. A Story that
was delivered is never sent again; when the conductor does not open it in time, the user is told. A notice goes the
same way. It is kept until the board or the record no longer shows what it is about: after that it would be new.

Before that Story the team's seven sessions are cleared (bin/clearing.py), one step in each pass: the conductor is
asked to save what only its session knows, the sessions are cleared after its answer, and then the Story is chosen
anew and handed over. The question goes the way of a notice. What a clearing waits for is what
read_board_and_hand_over() returns, and
goes_on() sees on this machine alone when the next pass is worth it. A clearing that failed, or that the conductor
refused, is not tried again for this Story: the user's mark (clearing.py skip) lets the Story go. When there is no
Story to hand over the last clearing is forgotten, so one that was half-way does not go on much later. The log has a
line for each session at the end; a stop right after the last step loses these, and state/clearing.json has them still.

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
import clearing  # noqa: E402
from alerts import notify_user, read_team, utcnow  # noqa: E402
from cao_api import Cao, CaoError  # noqa: E402
from gh_app import GitHubApp  # noqa: E402
from paca_api import Paca  # noqa: E402
from story_store import Claims, now, open_stories  # noqa: E402
from workplace import load  # noqa: E402
from choose import choose_next_story  # noqa: E402
from notices import Notice, notice  # noqa: E402

SENDER = 'devloop-receiver'
FAILURES = 3      # passes that failed in a row, before the user is told
SAVE = ('The sessions of the whole team, yours too, are cleared before the next Story starts. Save now what only this '
        'session knows: planning that is not on the board as a draft Story in Refinement without an assignee, and each '
        'standing instruction of the user with clearing.py note TEXT. Then run clearing.py saved {0}, with --stories '
        'and the keys of those drafts, and with --notes when you wrote notes. End that turn with this line of your '
        'own, and nothing after it:\nSAVED {0}\nWhen something cannot be saved, run clearing.py not-saved {0} --why '
        'TEXT instead: then nothing is cleared, and the user is told why')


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


def read_board_and_hand_over(cfg, store, notify=notify_user):
    """One pass with the real services. A failure is logged and counted, and the user is told when it lasts. Returns
    what a clearing waits for, for goes_on(), or None."""
    alerts, failures, waits = Alerts(cfg, store, notify), store.read('failures.json', 0), None
    try:
        waits = one_pass(cfg, store, Paca(cfg), GitHubApp(cfg), Cao(cfg), alerts)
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
    return waits


def one_pass(cfg, store, paca, gh, cao, alerts):
    claims = Claims(cfg)
    for claim in claims.given() + [row for row in claims.notices() if row['state'] == 'sending']:
        settle(cfg, store, claims, claim, cao, alerts)
    tell(cfg, store, claims, paca, cao, alerts)
    if paused(cfg, store):
        return alerts.keep('')
    choice = choose_next_story(cfg, paca, gh)
    if choice.problem:
        raise Failed(choice.problem)
    for story in choice.passed:
        if story.person:
            alerts.tell(f'story:{story.key}:{story.why}', f'{story.key} was not started',
                        f'{story.key} stays where it is on the board: {story.why}.')
        else:   # while it only waits, nobody looked whether an earlier reason still holds
            alerts.keep(f'story:{story.key}:')
    if not choice.story:
        if not claims.given():      # a Story whose message is not settled may have to go again
            clearing.drop(cfg)
        store.write('waits.json', {})
        return store.log('no Story to hand over')
    key, story_id = choice.story['key'], choice.story['id']
    alerts.keep('clearing:')
    terminal = conductor(cfg, store, cao, alerts, key)
    if not terminal:
        return
    waits = cleared(cfg, store, claims, paca, cao, alerts, key)
    if waits:
        return waits
    with claims.locked():
        claims.check(key, story_id)   # story.py open may have run since the list was read: then this pass ends here
        if paused(cfg, store):        # and so may the pause have begun
            return
        claim = claims.put(key, story_id, 'sending')
        mark = clearing.use_skip(cfg, key)
    if mark:
        store.log(f"{key} goes without a clearing: the mark of {mark['by']}, set at {mark['at']}")
    send(store, claims, claim, terminal, cao, f'DEVLOOP DISPATCH story={key}',
         'Read the Story on the board and run story.py open for it')


def cleared(cfg, store, claims, paca, cao, alerts, key):
    """Takes the next step of the clearing before this Story. '' when the Story may be handed over now, else what that
    waits for: the conductor's 'answer', a 'safe' moment, or the user's 'mark'."""
    data = clearing.read(cfg)
    row = data.get('clearing') or {}
    if 'skip' in data:
        return ''
    if row.get('story') != key or row['state'] in clearing.RUNS:
        if row.get('state') == 'failed':
            tell_failed(store, alerts, row)     # another Story came first before this was told
        try:
            row = clearing.ask(cfg, cao, key)
            if row['state'] == 'asked':
                tell(cfg, store, claims, paca, cao, alerts, save=True)
                still_waits(cfg, store, alerts, key, f"the conductor has not answered clearing {row['id']}")
                return 'answer'
            row = clearing.clear(cfg, cao)
        except clearing.Waits as exc:
            still_waits(cfg, store, alerts, key, exc)
            return 'safe'
        for role, session in row['sessions'].items():
            store.log(f"clearing {row['id']}: {role} {session['step']} at {session['at']}")
        store.log(f"clearing {row['id']}: {row['state']} {row['cleared']}"
                  + (f", {row['role']}: {row['why']}" if row['state'] == 'failed' else ''))
        if row['state'] == 'cleared':
            return 'safe'       # it took minutes: the next pass chooses anew
    if row['state'] == 'failed':
        tell_failed(store, alerts, row)
        return 'mark'
    return ''


def tell_failed(store, alerts, row):
    key = row['story']
    store.log(f"{key} waits: clearing {row['id']} failed")      # not why: that may be the conductor's words
    alerts.tell(f"clearing:{row['id']}", f'{key} was not started: the sessions were not all cleared',
                f"{row['cleared']} sessions were cleared before {key}. It stopped at {row['role']}: {row['why']}. "
                'Look at that session. clearing.py skip --by WHO starts the next Story without another clearing.')


def still_waits(cfg, store, alerts, key, why):
    """Logs why this Story waits, and tells the user once when it has waited too long, whatever it waited for."""
    store.log(f'{key} waits: {why}')
    first = store.read('waits.json', {})
    if first.get('story') != key:
        first = {'story': key, 'since': now()}
        store.write('waits.json', first)
    if late(cfg, first['since']):
        alerts.tell(f"clearing:{key}:{first['since']}", f'{key} still waits for the clearing of the sessions',
                    f"{key} has waited since {first['since']}. Now: {why}. Look at that session, or run clearing.py "
                    f'skip --by WHO to start {key} without a clearing.')


def goes_on(cfg, waits):
    """Is there a next step for a clearing that read_board_and_hand_over() said waits? Asks neither Paca nor GitHub."""
    data = clearing.read(cfg)
    if 'skip' in data or waits == 'answer' and data.get('clearing', {}).get('state') != 'asked':
        return True
    try:
        return waits == 'safe' and not clearing.safe(cfg, Cao(cfg))
    except (CaoError, OSError):
        return True     # the pass fails too then, and counts it


def tell(cfg, store, claims, paca, cao, alerts, save=False):
    """Sends the notice that each open Story has now and that was not sent; a clearing's question only with `save`."""
    stories = open_stories(cfg)
    found = {key: notice(cfg, data, paca) for key, data in stories.items()}
    row = clearing.read(cfg).get('clearing') or {}
    if row.get('state') == 'asked':
        found[f"clearing {row['id']}"] = Notice('save', f"DEVLOOP SAVE clearing={row['id']}",
                                                SAVE.format(row['id']), True)
    with claims.locked():
        for row in claims.notices():
            if not found.get(row['story']) or found[row['story']].about != row['about']:
                claims.drop(row['story'], row['about'])
    sent = [row['story'] for row in claims.notices()]
    for key, new in found.items():
        if not new or key in sent or new.about == 'save' and not save:
            continue
        terminal = conductor(cfg, store, cao, alerts, key)
        if not terminal or new.waits and paused(cfg, store):
            continue
        with claims.locked():
            claim = claims.put(key, stories.get(key, {}).get('story_id'), 'sending', new.about)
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
    if late(cfg, claim['updated_at']):
        alerts.tell(f"open:{claim['claim']}", f'the conductor has not opened {key}',
                    f"{key} was handed to the conductor at {claim['updated_at']} and has no record yet. No other "
                    'Story starts until it has one. Look at the conductor. If it never saw the message, tell it to '
                    f'start {key}.')
    store.log(f'{key} was handed over and is not open yet')


def late(cfg, since):
    waits = utcnow() - datetime.strptime(since, '%Y-%m-%dT%H:%M:%S%z')
    return waits.total_seconds() >= cfg['paca_receiver']['open_within_seconds']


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
