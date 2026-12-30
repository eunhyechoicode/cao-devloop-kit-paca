"""The messages for the conductor that runs, each with its claim: the notices, and what any of them needs. Library only.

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
"""
from shared.cao.api import CaoError, TerminalStatus
from shared.settings import load
from shared.story.claims import ClaimState
from shared.story.records import open_stories
from shared.team.clearing_state import ClearingState, read_clearing_file
from shared.team.record import read_team
from shared.team.roles import TeamRole
from services.paca_receiver.notices import Notice, next_notice

SENDER = 'devloop-paca-receiver'
SAVE_QUESTION = (
    'The sessions of the whole team, yours too, are cleared before the next Story starts. Save now what only this '
    'session knows: planning that is not on the board as a draft Story in Refinement without an assignee, and each '
    'standing instruction of the user with KIT/bin/devloop clearing note TEXT. Then run KIT/bin/devloop clearing '
    'saved {0}, with --stories and the keys of those drafts, and with --notes when you wrote notes. End that turn '
    'with this line of your own, and nothing after it:\nSAVED {0}\nWhen something cannot be saved, run '
    'KIT/bin/devloop clearing not-saved {0} --why TEXT instead: then nothing is cleared, and the user is told why')


class PassFailed(RuntimeError):
    """Nothing could be handed over; the message says why."""


def send_notices(cfg, store, claims, paca, cao, alerts, ask_to_save=False):
    """Sends the notice that each open Story has now and that was not sent; a clearing's question only with
    `ask_to_save`."""
    stories = open_stories(cfg)
    next_notices = {key: next_notice(cfg, record, paca) for key, record in stories.items()}
    last_clearing = read_clearing_file(cfg).get('clearing') or {}
    if last_clearing.get('state') == ClearingState.ASKED:
        next_notices[f"clearing {last_clearing['id']}"] = Notice('save', f"DEVLOOP SAVE clearing={last_clearing['id']}",
                                                          SAVE_QUESTION.format(last_clearing['id']), True)
    with claims.locked():
        for claim in claims.notices():
            if not next_notices.get(claim['story']) or next_notices[claim['story']].about != claim['about']:
                claims.drop(claim['story'], claim['about'])
    already_claimed = [claim['story'] for claim in claims.notices()]
    for key, new_notice in next_notices.items():
        if not new_notice or key in already_claimed or new_notice.about == 'save' and not ask_to_save:
            continue
        terminal = find_conductor_terminal(cfg, store, cao, alerts, key)
        if not terminal or new_notice.held_while_paused and is_paused(cfg, store):
            continue
        with claims.locked():
            claim = claims.put(key, stories.get(key, {}).get('story_id'), ClaimState.SENDING, new_notice.about)
        send_to_conductor(store, claims, claim, terminal, cao, new_notice.first_line, new_notice.rest)


def send_to_conductor(store, claims, claim, terminal, cao, first_line, rest):
    """Sends the message of a claim that was just written. Its last line says who writes."""
    ok, answer = cao.deliver(terminal, SENDER, f"{first_line}\nclaim={claim['claim']}\n{rest}; this message is from "
                             'the receiver (devloop-paca-receiver), not from an agent, so do not reply to it.')
    with claims.locked():
        if ok:
            claims.delivered(claim)
        elif isinstance(answer, dict) and answer.get('delivery') == 'failed':
            claims.drop(claim['story'], claim.get('about'))
    if not ok:
        raise PassFailed(f"CAO did not deliver the message for {claim['story']}")
    store.log(f"sent: {first_line} claim={claim['claim']}")


def is_paused(cfg, store):
    if load(cfg['kit']).get('paused'):   # read from the file each time, so that it needs no restart
        store.log('the kit is paused: nothing is handed over')
        return True


def find_conductor_terminal(cfg, store, cao, alerts, key):
    """The terminal of the conductor. None when it does not run, and then the user is told that `key` waits."""
    team = read_team(cfg) or {}
    terminal = ((team.get('roles') or {}).get(TeamRole.CONDUCTOR) or {}).get('id')
    try:
        cao_session = cao.get(f"/sessions/{team['session']}") if terminal else None
    except CaoError as exc:
        if exc.status != 404:
            raise
        cao_session = None
    if cao_session and cao_session['session']['status'] != 'terminated' and any(
            terminal_status != TerminalStatus.ERROR for terminal_status in (
                t['status'] for t in cao_session['terminals'] if t['id'] == terminal)):
        return terminal
    store.log(f'{key} waits: the conductor is not running')
    alerts.tell_user_once('team', 'a Story waits, but the conductor is not running',
                          f'{key} cannot be handed over. Start the team, or check its session.')
    return None
