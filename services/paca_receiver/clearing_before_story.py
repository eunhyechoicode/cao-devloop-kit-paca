"""The clearing before a Story: its next step in this pass, and when the next pass is worth it. Library only.

Before that Story the team's seven sessions are cleared (clear_sessions.py), one step in each pass: the conductor is
asked to save what only its session knows, the sessions are cleared after its answer, and then the Story is chosen
anew and handed over. The question goes the way of a notice. What a clearing waits for is what
read_board_and_hand_over() returns, and clearing_can_go_on() sees on this machine alone when the next pass is
worth it. A clearing that failed, or that the conductor
refused, is not tried again for this Story: the user's mark (`devloop clearing skip`) lets the Story go. When there is
no Story to hand over the last clearing is forgotten, so one that was half-way does not go on much later. None of these
steps is taken while an installed profile names a file of the kit that is gone (installed_profiles.py), while the team
runs with other profiles than the settings name, or while an installed profile or an agent is from before the roles
changed. The log has a line for each session at the end; a stop right after
the last step loses these, and state/clearing.json has them still.
"""
from enum import StrEnum

from shared.cao.api import Cao, CaoError
from shared.program_state import write_heartbeat
from shared.settings import deep_merge
from shared.story.records import now
from shared.team.clear_sessions import ClearingMustWait, clear_sessions, get_or_start_clearing, why_clearing_must_wait
from shared.team.clearing_state import RUNNING_STATES, ClearingState, read_clearing_file
from shared.team.installed_profiles import file_that_is_gone, has_profile_with_old_role
from shared.team.record import OLD_ROLES, OTHER_PROFILES, has_agent_with_old_role, other_profiles
from shared.team.roles import ROLE_ORDER, agent_name
from services.paca_receiver.conductor_messages import send_notices
from services.paca_receiver.follow_up_claim import is_overdue


class ClearingWaitsFor(StrEnum):
    """What has to come before the next step of a clearing."""
    INSTALL = 'install'             # the user installs the profiles again, or starts the team with them
    ANSWER = 'answer'               # the conductor's
    SAFE = 'safe'                   # a moment in which the sessions may be cleared
    MARK = 'mark'                   # the user's, of `devloop clearing skip`


def old_profiles_problem(cfg):
    """'' when the team runs with the settings' profiles, these have the roles of today and each file that they name is
    there, else what to do."""
    # The receiver keeps its `team.name` until a restart, so what the files say now is compared too.
    in_files = deep_merge(cfg.files['workplace.toml'], cfg.files['workplace.local.toml'])
    if other_profiles(cfg) or other_profiles({**in_files, 'state_dir': cfg['state_dir']}):
        return OTHER_PROFILES
    # Before the files, so that the user is told once: an agent can be an old one when all installed profiles are new.
    if has_profile_with_old_role(cfg) or has_agent_with_old_role(cfg):
        return OLD_ROLES
    return file_that_is_gone(cfg, ROLE_ORDER)


def take_next_clearing_step(cfg, store, claims, paca, cao, alerts, key):
    """Takes the next step of the clearing before this Story. '' when the Story may be handed over now, else what that
    waits for, as ClearingWaitsFor."""
    problem = old_profiles_problem(cfg)
    if problem:
        store.log(f'{key} waits: {problem}')
        alerts.tell_or_remind_user(f'profile:{problem}', f'{key} was not started: the profiles are old',
                                   f'{key} waits, and no session is cleared: {problem}.')
        return ClearingWaitsFor.INSTALL
    clearing_file = read_clearing_file(cfg)
    last_clearing = clearing_file.get('clearing') or {}
    if 'skip' in clearing_file:
        return ''
    if last_clearing.get('story') != key or last_clearing['state'] in RUNNING_STATES:
        if last_clearing.get('state') == ClearingState.FAILED:
            # Another Story came first before this was told.
            report_failed_clearing(cfg, store, alerts.tell_user_once, last_clearing)
        try:
            last_clearing = get_or_start_clearing(cfg, cao, key)
            if last_clearing['state'] == ClearingState.ASKED:
                send_notices(cfg, store, claims, paca, cao, alerts, ask_to_save=True)
                report_waiting_story(cfg, store, alerts, key,
                                     f"the conductor has not answered clearing {last_clearing['id']}")
                return ClearingWaitsFor.ANSWER
            last_clearing = clear_sessions(cfg, cao, lambda: write_heartbeat(store))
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
        report_failed_clearing(cfg, store, alerts.tell_or_remind_user, last_clearing)
        return ClearingWaitsFor.MARK
    return ''


def report_failed_clearing(cfg, store, tell_user, clearing):
    """Logs it, and tells the user with `tell_user`, one of the two ways of Alerts."""
    key = clearing['story']
    store.log(f"{key} waits: clearing {clearing['id']} failed")      # not why: that may be the conductor's words
    tell_user(f"clearing:{clearing['id']}", f'{key} was not started: the sessions were not all cleared',
              f"{clearing['cleared']} sessions were cleared before {key}. It stopped at "
              f"{agent_name(cfg['team']['name'], clearing['role'])}: {clearing['why']}. Look at that "
              'session. devloop clearing skip --by WHO starts the next Story without another clearing.')


def report_waiting_story(cfg, store, alerts, key, reason):
    """Logs why this Story waits, and tells the user when it has waited too long, whatever it waits for now."""
    store.log(f'{key} waits: {reason}')
    wait = store.read('waits.json', {})
    if wait.get('story') != key:
        wait = {'story': key, 'since': now()}
        store.write('waits.json', wait)
    if is_overdue(cfg, wait['since']):
        alerts.tell_or_remind_user(f"clearing:{key}:{wait['since']}",
                                   f'{key} still waits for the clearing of the sessions',
                                   f"{key} has waited since {wait['since']}. Now: {reason}. Look at that session, or "
                                   f'run devloop clearing skip --by WHO to start {key} without a clearing.')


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
