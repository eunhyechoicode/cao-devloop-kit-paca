"""Tells the conductor that runs what the board has for it, each thing once: one message in its CAO inbox. That is
an answer, a stop or its end for a Story that it works on (notices.py), or the next Story (choose.py). Library only.

read_board_and_hand_over() is one pass, and board_reader.py says when.
What was sent without an answer of CAO is settled first. Then the
board is read for the open Stories, and at last the Story that choose_next_story() names is handed over; a claim
that has no record yet holds the one free place. While the kit is paused only a stop is told.

Once: the claim is written as `sending` before the message goes out, and as `delivered` when CAO says that it has it.
When the answer was lost, or the receiver stopped in between, the next pass looks for the claim's id in the inbox.
The message is there: it was delivered. It is not: the claim is dropped, and the board decides again. A Story that
was delivered is never sent again; when the conductor does not open it in time, the user is told. A notice goes the
same way. It is kept until the board or the record no longer shows what it is about: after that it would be new.

The user is told of a cause once, and again only when it was gone meanwhile (state/devloop-paca-receiver/alerts.json).
An alert that no channel took is sent again at the next pass.

Its parts stand in follow_up_claim.py, conductor_messages.py and clearing_before_story.py, with what is known of each.

Two events of Paca for the same change lead to one read or to two. The second one finds the claim or the record.
"""
from shared.alerts import notify_user  # noqa: E402
from shared.clock import utcnow  # noqa: E402
from shared.team.clear_sessions import forget_last_clearing, use_up_skip_mark
from shared.cao.api import Cao  # noqa: E402
from shared.github.api import GitHubApp  # noqa: E402
from shared.paca.api import Paca  # noqa: E402
from shared.story.claims import Claims, ClaimState
from services.paca_receiver.choose import choose_next_story
from services.paca_receiver.clearing_before_story import take_next_clearing_step
from services.paca_receiver.conductor_messages import (PassFailed, find_conductor_terminal, is_paused, send_notices,
                                                       send_to_conductor)
from services.paca_receiver.follow_up_claim import follow_up_claim


class Alerts:
    def __init__(self, cfg, store, notify):
        self.cfg, self.store, self.notify = cfg, store, notify
        self.sent, self.seen = store.read('alerts.json', {}), set()

    def tell_user_once(self, key, title, body):
        self.seen.add(key)
        if key not in self.sent and self.notify(self.cfg, self.store, f'[devloop] {title}', body):
            self.sent[key] = utcnow().isoformat()
            self.store.write('alerts.json', self.sent)

    def keep_all_with_prefix(self, prefix):
        """This pass does not say whether these causes are gone."""
        self.seen.update(key for key in self.sent if key.startswith(prefix))

    def forget_gone_causes(self):
        """At the end of a pass: the causes that it did not see are gone."""
        if set(self.sent) - self.seen:
            self.sent = {key: at for key, at in self.sent.items() if key in self.seen}
            self.store.write('alerts.json', self.sent)


def read_board_and_hand_over(cfg, store, notify=notify_user):
    """One pass with the real services. A failure is logged and counted, and the user is told when it lasts. Returns
    what a clearing waits for, for clearing_can_go_on(), or None."""
    alerts, failures, clearing_waits_for = Alerts(cfg, store, notify), store.read('failures.json', 0), None
    try:
        clearing_waits_for = hand_over_next_story(cfg, store, Paca(cfg), GitHubApp(cfg), Cao(cfg), alerts)
        alerts.forget_gone_causes()
        failures = 0
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - SystemExit: GitHubApp without its settings
        failures += 1
        store.log(f'the pass failed ({failures} in a row): {exc}')
        if failures >= cfg['paca_receiver']['read_error_limit']:
            alerts.tell_user_once('failing', 'no Story can be handed over',
                                  f'{failures} reads in a row failed: {str(exc)[:200]}. No new Story starts, and '
                                  'the conductor may not hear of an answer or a stop on the board.')
    store.write('failures.json', failures)
    return clearing_waits_for


def hand_over_next_story(cfg, store, paca, gh, cao, alerts):
    """Settles the open claims, sends the notices, and then chooses one Story and hands it over. Returns what its
    clearing waits for, or None."""
    claims = Claims(cfg)
    for claim in claims.given() + [notice for notice in claims.notices() if notice['state'] == ClaimState.SENDING]:
        follow_up_claim(cfg, store, claims, claim, cao, alerts)
    send_notices(cfg, store, claims, paca, cao, alerts)
    if is_paused(cfg, store):
        return alerts.keep_all_with_prefix('')
    choice = choose_next_story(cfg, paca, gh)
    if choice.problem:
        raise PassFailed(choice.problem)
    for skipped in choice.skipped_stories:
        if skipped.needs_person:
            alerts.tell_user_once(f'story:{skipped.key}:{skipped.reason}', f'{skipped.key} was not started',
                                  f'{skipped.key} stays where it is on the board: {skipped.reason}.')
        else:   # while it only waits, nobody looked whether an earlier reason still holds
            alerts.keep_all_with_prefix(f'story:{skipped.key}:')
    if not choice.story:
        if not claims.given():      # a Story whose message is not settled may have to go again
            forget_last_clearing(cfg)
        store.write('waits.json', {})
        return store.log('no Story to hand over')
    key, story_id = choice.story['key'], choice.story['id']
    alerts.keep_all_with_prefix('clearing:')
    terminal = find_conductor_terminal(cfg, store, cao, alerts, key)
    if not terminal:
        return alerts.keep_all_with_prefix('profile:')      # nobody looked at the profiles
    clearing_waits_for = take_next_clearing_step(cfg, store, claims, paca, cao, alerts, key)
    if clearing_waits_for:
        return clearing_waits_for
    with claims.locked():
        claims.check(key, story_id)   # `devloop story open` may have run since the list was read: then the pass ends
        if is_paused(cfg, store):     # and so may the pause have begun
            return
        claim = claims.put(key, story_id, ClaimState.SENDING)
        skip_mark = use_up_skip_mark(cfg, key)
    if skip_mark:
        store.log(f"{key} goes without a clearing: the mark of {skip_mark['by']}, set at {skip_mark['at']}")
    send_to_conductor(store, claims, claim, terminal, cao, f'DEVLOOP DISPATCH story={key}',
                      'Read the Story on the board and run devloop story open for it')
