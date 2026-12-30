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

Before that Story the team's seven sessions are cleared (clear_sessions.py), one step in each pass: the conductor is
asked to save what only its session knows, the sessions are cleared after its answer, and then the Story is chosen
anew and handed over. The question goes the way of a notice. What a clearing waits for is what
read_board_and_hand_over() returns, and clearing_can_go_on() sees on this machine alone when the next pass is
worth it. A clearing that failed, or that the conductor
refused, is not tried again for this Story: the user's mark (`devloop clearing skip`) lets the Story go. When there is
no Story to hand over the last clearing is forgotten, so one that was half-way does not go on much later. None of these
steps is taken while an installed profile names a file of the kit that is gone (installed_profiles.py), or while the
team runs with other profiles than the settings name. The log has a line for each session at the end; a stop right after
the last step loses these, and state/clearing.json has them still.

The user is told of a cause once, and again only when it was gone meanwhile (state/devloop-paca-receiver/alerts.json).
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
from datetime import datetime
from enum import StrEnum

from shared.alerts import notify_user  # noqa: E402
from shared.clock import utcnow  # noqa: E402
from shared.team.clear_sessions import (ClearingMustWait, clear_sessions, forget_last_clearing, get_or_start_clearing,
                                        use_up_skip_mark, why_clearing_must_wait)
from shared.team.clearing_state import RUNNING_STATES, ClearingState, read_clearing_file
from shared.team.installed_profiles import file_that_is_gone
from shared.team.record import OTHER_PROFILES, other_profiles, read_team  # noqa: E402
from shared.team.roles import ROLE_ORDER, TeamRole
from shared.cao.api import Cao, CaoError  # noqa: E402
from shared.github.api import GitHubApp  # noqa: E402
from shared.paca.api import Paca  # noqa: E402
from shared.story.claims import Claims, ClaimState
from shared.story.records import now, open_stories
from shared.settings import load
from services.paca_receiver.choose import choose_next_story
from services.paca_receiver.notices import Notice, next_notice

SENDER = 'devloop-paca-receiver'
SAVE = ('The sessions of the whole team, yours too, are cleared before the next Story starts. Save now what only this '
        'session knows: planning that is not on the board as a draft Story in Refinement without an assignee, and each '
        'standing instruction of the user with KIT/bin/devloop clearing note TEXT. Then run KIT/bin/devloop clearing '
        'saved {0}, with --stories and the keys of those drafts, and with --notes when you wrote notes. End that turn '
        'with this line of your own, and nothing after it:\nSAVED {0}\nWhen something cannot be saved, run '
        'KIT/bin/devloop clearing not-saved {0} --why TEXT instead: then nothing is cleared, and the user is told why')


class ClearingWaitsFor(StrEnum):
    """What has to come before the next step of a clearing."""
    INSTALL = 'install'             # the user installs the profiles again, or starts the team with them
    ANSWER = 'answer'               # the conductor's
    SAFE = 'safe'                   # a moment in which the sessions may be cleared
    MARK = 'mark'                   # the user's, of `devloop clearing skip`


class PassFailed(RuntimeError):
    """Nothing could be handed over; the message says why."""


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


def old_profiles_problem(cfg):
    """'' when the team runs with the settings' profiles and each file that these name is there, else what to do."""
    return OTHER_PROFILES if other_profiles(cfg) else file_that_is_gone(cfg, ROLE_ORDER)


def take_next_clearing_step(cfg, store, claims, paca, cao, alerts, key):
    """Takes the next step of the clearing before this Story. '' when the Story may be handed over now, else what that
    waits for, as ClearingWaitsFor."""
    problem = old_profiles_problem(cfg)
    if problem:
        store.log(f'{key} waits: {problem}')
        alerts.tell_user_once(f'profile:{problem}', f'{key} was not started: the profiles are old',
                              f'{key} waits, and no session is cleared: {problem}.')
        return ClearingWaitsFor.INSTALL
    clearing_file = read_clearing_file(cfg)
    last_clearing = clearing_file.get('clearing') or {}
    if 'skip' in clearing_file:
        return ''
    if last_clearing.get('story') != key or last_clearing['state'] in RUNNING_STATES:
        if last_clearing.get('state') == ClearingState.FAILED:
            report_failed_clearing(store, alerts, last_clearing)   # another Story came first before this was told
        try:
            last_clearing = get_or_start_clearing(cfg, cao, key)
            if last_clearing['state'] == ClearingState.ASKED:
                send_notices(cfg, store, claims, paca, cao, alerts, ask_to_save=True)
                report_waiting_story(cfg, store, alerts, key,
                                     f"the conductor has not answered clearing {last_clearing['id']}")
                return ClearingWaitsFor.ANSWER
            last_clearing = clear_sessions(cfg, cao)
        except ClearingMustWait as exc:
            report_waiting_story(cfg, store, alerts, key, exc)
            return ClearingWaitsFor.SAFE
        for role, session in last_clearing['sessions'].items():
            store.log(f"clearing {last_clearing['id']}: {role} {session['step']} at {session['at']}")
        store.log(f"clearing {last_clearing['id']}: {last_clearing['state']} {last_clearing['cleared']}"
                  + (f", {last_clearing['role']}: {last_clearing['why']}"
                     if last_clearing['state'] == ClearingState.FAILED else ''))
        if last_clearing['state'] == ClearingState.CLEARED:
            return ClearingWaitsFor.SAFE        # it took minutes: the next pass chooses anew
    if last_clearing['state'] == ClearingState.FAILED:
        report_failed_clearing(store, alerts, last_clearing)
        return ClearingWaitsFor.MARK
    return ''


def report_failed_clearing(store, alerts, failed):
    key = failed['story']
    store.log(f"{key} waits: clearing {failed['id']} failed")      # not why: that may be the conductor's words
    alerts.tell_user_once(f"clearing:{failed['id']}", f'{key} was not started: the sessions were not all cleared',
                          f"{failed['cleared']} sessions were cleared before {key}. It stopped at {failed['role']}: "
                          f"{failed['why']}. Look at that session. devloop clearing skip --by WHO starts the next "
                          'Story without another clearing.')


def report_waiting_story(cfg, store, alerts, key, reason):
    """Logs why this Story waits, and tells the user once when it has waited too long, whatever it waited for."""
    store.log(f'{key} waits: {reason}')
    wait = store.read('waits.json', {})
    if wait.get('story') != key:
        wait = {'story': key, 'since': now()}
        store.write('waits.json', wait)
    if is_overdue(cfg, wait['since']):
        alerts.tell_user_once(f"clearing:{key}:{wait['since']}", f'{key} still waits for the clearing of the sessions',
                              f"{key} has waited since {wait['since']}. Now: {reason}. Look at that session, or run "
                              f'devloop clearing skip --by WHO to start {key} without a clearing.')


def clearing_can_go_on(cfg, waits_for):
    """Is there a next step for a clearing that read_board_and_hand_over() said waits? Asks neither Paca nor GitHub."""
    if waits_for == ClearingWaitsFor.INSTALL:
        return not old_profiles_problem(cfg)
    clearing_file = read_clearing_file(cfg)
    if 'skip' in clearing_file or (waits_for == ClearingWaitsFor.ANSWER and
                                   clearing_file.get('clearing', {}).get('state') != ClearingState.ASKED):
        return True
    try:
        return waits_for == ClearingWaitsFor.SAFE and not why_clearing_must_wait(cfg, Cao(cfg))
    except (CaoError, OSError):
        return True     # the pass fails too then, and counts it


def send_notices(cfg, store, claims, paca, cao, alerts, ask_to_save=False):
    """Sends the notice that each open Story has now and that was not sent; a clearing's question only with
    `ask_to_save`."""
    stories = open_stories(cfg)
    next_notices = {key: next_notice(cfg, record, paca) for key, record in stories.items()}
    last_clearing = read_clearing_file(cfg).get('clearing') or {}
    if last_clearing.get('state') == ClearingState.ASKED:
        next_notices[f"clearing {last_clearing['id']}"] = Notice('save', f"DEVLOOP SAVE clearing={last_clearing['id']}",
                                                          SAVE.format(last_clearing['id']), True)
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
        alerts.tell_user_once(f"open:{claim['claim']}", f'the conductor has not opened {key}',
                              f"{key} was handed to the conductor at {claim['updated_at']} and has no record yet. No "
                              'other Story starts until it has one. Look at the conductor. If it never saw the '
                              f'message, tell it to start {key}.')
    store.log(f'{key} was handed over and is not open yet')


def is_overdue(cfg, since):
    waited = utcnow() - datetime.strptime(since, '%Y-%m-%dT%H:%M:%S%z')
    return waited.total_seconds() >= cfg['paca_receiver']['open_within_seconds']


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
            t['id'] == terminal and t['status'] != 'error' for t in cao_session['terminals']):
        return terminal
    store.log(f'{key} waits: the conductor is not running')
    alerts.tell_user_once('team', 'a Story waits, but the conductor is not running',
                          f'{key} cannot be handed over. Start the team, or check its session.')
    return None
