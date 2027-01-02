"""What became of a claim since the last pass: whether its message arrived, and whether the conductor opened the Story
in time. Library only."""
from datetime import datetime

from shared.clock import utcnow
from shared.story.claims import ClaimState
from services.paca_receiver.conductor_messages import SENDER, find_conductor_terminal


def follow_up_claim(cfg, store, claims, claim, cao, alerts):
    """Settles a notice, or a claim without a record: it is given up when its message never arrived. Else the notice
    is told, and the claim holds the place, so that choose_next_story() gives no Story."""
    key = claim['story']
    if claim['state'] == ClaimState.SENDING:
        terminal = find_conductor_terminal(cfg, store, cao, alerts, key)
        if not terminal:
            return
        arrived = any(f"claim={claim['claim']}" in m['message'].splitlines()
                      for m in cao.inbox(terminal, limit=50, sender_id=SENDER))
        with claims.locked():
            claims.delivered(claim) if arrived else claims.drop(key, claim.get('about'))
        store.log(f"{key}: the message of claim={claim['claim']} {'is there' if arrived else 'never arrived'}")
        return
    if is_overdue(cfg, claim['updated_at']):
        alerts.tell_or_remind_user(f"open:{claim['claim']}", f'the conductor has not opened {key}',
                                   f"{key} was handed to the conductor at {claim['updated_at']} and has no record yet. "
                                   'No other Story starts until it has one. Look at the conductor. If it never saw the '
                                   f'message, tell it to start {key}.')
    store.log(f'{key} was handed over and is not open yet')


def is_overdue(cfg, since):
    waited = utcnow() - datetime.strptime(since, '%Y-%m-%dT%H:%M:%S%z')
    return waited.total_seconds() >= cfg['paca_receiver']['open_within_seconds']
