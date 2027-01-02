"""The rules for a team that stands still although there is a Story to do. No I/O: watch.py passes what it read.

Kinds (the times come from workplace.toml "watch"; after a pause they start anew):
  idle_team     no Story is open, and the receiver's last_pass.json names one that could have started for
                idle_team_seconds. The clearing before it may run for paca_receiver.open_within_seconds
  nobody_works  a Story is open and not stopped, and for idle_team_seconds no agent worked and its history got no entry.
                Not while the Story waits for GitHub
  no_progress   that history got no entry for no_progress_seconds, whatever the agents do

A look of the merge gate that changes nothing adds no entry: its WAIT stands beside the history, in `gate_wait`.
"""
from collections import namedtuple
from enum import StrEnum

from shared.cao.api import TerminalStatus
from shared.clock import time_text
from shared.github.checks import CheckResult
from shared.settings import dotted
from shared.team.clearing_state import RUNNING_STATES, ClearingState
from shared.team.roles import TeamRole
from services.pr_watch.health import minutes, parse_ts


class StandstillKind(StrEnum):
    IDLE_TEAM = 'idle_team'
    NOBODY_WORKS = 'nobody_works'
    NO_PROGRESS = 'no_progress'


class IdleReason(StrEnum):
    """Why a Story that could start does not, as far as it is known."""
    NO_TEAM = 'no_team'
    CONDUCTOR_NOT_RUNNING = 'conductor_not_running'
    ERROR = 'error'                     # the last pass of the receiver failed. The key has its first word too
    NOT_OPENED = 'not_opened'           # the conductor has the Story, and there is no record yet
    OLD_PROFILES = 'old_profiles'       # so no session is cleared
    CLEARING_FAILED = 'clearing_failed'
    CLEARING = 'clearing'
    UNKNOWN = 'unknown'


# `is_told`: another alert has told the user of this cause, so this one is not sent beside it.
Standstill = namedtuple('Standstill', 'key title body is_told')
# What the receiver left in its files: last_pass.json, waits.json, alerts.json, state/clearing.json and the open claims.
ReceiverNotes = namedtuple('ReceiverNotes', 'last_pass waits alerts clearing_file claims')
ABOUT_CONDUCTOR = 'health:conductor:'       # the keys of the alerts about the conductor itself, which go to the user
# The alert of devloop-pr-watch that it cannot reach a server -> how the receiver's error about the same one begins.
SAME_ERROR = {'watch:cao_unreachable': 'cao ', 'watch:github_errors': 'GitHub cannot be read'}


def parse_time(value):
    """None also for what is no text: a file can have anything in the place of a time."""
    return parse_ts(value) if isinstance(value, str) else None


def has_lasted(since, limit, now):
    return (now - since).total_seconds() >= limit


def find_standstills_of_open_stories(stories, agents, pull_requests, active, unpaused_at, worked_until, now, limits):
    """([Standstill], the kinds that this look cannot decide). `agents` are the snapshots of health.py by role, and
    `pull_requests` those of github_poll.py by number, each None when they could not be read. `active` has the keys of
    what the look found before, `worked_until` is when the last agent stopped processing, also one that is gone."""
    found, undecided = [], set()
    is_told = any(key.startswith(ABOUT_CONDUCTOR) for key in active)
    for story, data in stories.items():
        if data.get('blocked'):
            continue
        last = (data.get('history') or [{}])[-1]
        last_at = parse_time(last.get('at'))
        if not last_at:
            undecided.update((StandstillKind.NOBODY_WORKS, StandstillKind.NO_PROGRESS))
            continue
        still_since = max(last_at, unpaused_at or last_at)
        last_step = ' '.join(filter(None, (last.get('event'), last.get('task'), last.get('status'))))
        words = (f'Its record got no entry for {minutes(now - still_since)} minutes. The last step was `{last_step}` '
                 f"at {last['at']}. Look at the conductor's window.")
        if has_lasted(still_since, limits['no_progress_seconds'], now):
            found.append(Standstill(f'{StandstillKind.NO_PROGRESS}:{story}', f'[devloop] {story} makes no progress',
                                    f'{story} is open and not stopped. {words}', is_told))
            continue
        if agents is None or (data.get('pr') and pull_requests is None):
            undecided.add(StandstillKind.NOBODY_WORKS)
            continue
        if waits_for_github((pull_requests or {}).get(str(data.get('pr')))):
            continue
        if nobody_has_worked(agents, max(still_since, worked_until or still_since), limits['idle_team_seconds'], now):
            found.append(Standstill(f'{StandstillKind.NOBODY_WORKS}:{story}', f'[devloop] nobody works on {story}',
                                    f'{story} is open and not stopped, and no agent is processing. {words}', is_told))
    return found, undecided


def waits_for_github(pull_request):
    """Does GitHub have the next step, as the pull request shows it on its head now?"""
    if not pull_request or pull_request['state'] != 'open':
        return False
    return pull_request['auto_merge'] or any(pull_request['checks'].get(name) == CheckResult.PENDING
                                             for name in pull_request['required'])


def is_any_processing(agents):
    return TerminalStatus.PROCESSING in [agent['status'] for agent in agents.values()]


def nobody_has_worked(agents, still_since, limit, now):
    """Is no agent processing, and was it so for this long? `since` of a snapshot is its last change: an agent that
    waits for a command in the background is idle for a while too."""
    if is_any_processing(agents):
        return False
    return has_lasted(max([still_since, *(parse_ts(agent['since']) for agent in agents.values())]), limit, now)


def find_idle_team(notes, story_keys, has_team, agents, active, not_before, now, cfg):
    """The same for a team without an open Story. `story_keys` are those with a record here, `not_before` is when a
    pause or a stop of the receiver ended."""
    story = notes.last_pass.get('startable_story', {})
    if story is None:
        return [], set()
    key, since = dotted(story, 'key'), parse_time(dotted(story, 'since'))
    if not isinstance(key, str) or not since:
        return [], {StandstillKind.IDLE_TEAM}
    if key in story_keys:
        return [], set()
    claim = next((claim for claim in notes.claims if claim['story'] == key), None)
    since = max(since, not_before or since)
    handed_over_at = parse_time(claim['updated_at']) if claim else None
    if not has_lasted(max(since, handed_over_at or since), cfg['watch']['idle_team_seconds'], now):
        return [], set()
    if clearing_state_before(notes, key) in RUNNING_STATES:
        begun_at = parse_time(notes.waits.get('since') if notes.waits.get('story') == key
                              else notes.clearing_file['clearing'].get('asked_at'))
        if not has_lasted(max(since, begun_at or since), cfg['paca_receiver']['open_within_seconds'], now):
            return [], set()
    idle_reason, words, keys_of_receiver, keys_of_look = find_idle_reason(notes, key, claim, has_team, agents)
    told_by_receiver = [name for name, at in notes.alerts.items() if name.startswith(keys_of_receiver)
                        and parse_time(at) and not has_lasted(parse_time(at), cfg['watch']['remind_seconds'], now)]
    told_by_look = [name for name in active if name.startswith(keys_of_look)]
    return [Standstill(
        f'{StandstillKind.IDLE_TEAM}:{key}:{idle_reason}', f'[devloop] the team is idle, and {key} could start',
        f'{key} has waited since {time_text(since)}, for {minutes(now - since)} minutes, and no Story is open: '
        f"{words}. The last pass of devloop-paca-receiver was at {notes.last_pass.get('at')}.",
        bool(told_by_receiver or told_by_look))], set()


def clearing_state_before(notes, story):
    """The state of the clearing before this Story. It counts as asked for while the receiver still waits for a moment
    in which it can begin. None without one, and with the user's mark of `devloop clearing skip`."""
    if 'skip' in notes.clearing_file:
        return None
    clearing = notes.clearing_file.get('clearing') or {}
    if clearing.get('story') == story:
        return clearing.get('state')
    return ClearingState.ASKED if notes.waits.get('story') == story else None


def conductor_is_not_running(notes, agents):
    """When the agents could not be read, the receiver's word counts."""
    if agents is None:
        return 'team' in notes.alerts
    terminal_status = agents.get(TeamRole.CONDUCTOR, {}).get('status')
    return terminal_status in (None, TerminalStatus.ERROR)      # None: its terminal is gone


def find_idle_reason(notes, story, claim, has_team, agents):
    """(the first IdleReason that holds, its words, how the keys of the receiver's alerts about it begin, and how those
    of this look do)."""
    problem = str(notes.last_pass.get('problem') or '')
    old_profiles = next((name.partition(':')[2] for name in notes.alerts if name.startswith('profile:')), '')
    clearing_state = clearing_state_before(notes, story)
    if not has_team:
        return IdleReason.NO_TEAM, 'no team is started, run bin/devloop team up', ('team',), ()
    if conductor_is_not_running(notes, agents):
        return IdleReason.CONDUCTOR_NOT_RUNNING, 'the conductor is not running', ('team',), (ABOUT_CONDUCTOR,)
    if problem:
        return (f"{IdleReason.ERROR}:{problem.partition(' ')[0]}",
                f'the last pass of the receiver failed with `{problem[:200]}`', ('failing',),
                tuple(name for name, beginning in SAME_ERROR.items() if problem.startswith(beginning)))
    if claim:
        return (IdleReason.NOT_OPENED, 'the conductor got it and has not opened it', (f"open:{claim['claim']}",),
                (ABOUT_CONDUCTOR,))
    if old_profiles:
        return IdleReason.OLD_PROFILES, f'no session is cleared, {old_profiles}', ('profile:',), ()
    if clearing_state == ClearingState.FAILED:
        return (IdleReason.CLEARING_FAILED, 'the clearing of the sessions failed, see bin/devloop clearing status',
                (f"clearing:{notes.clearing_file['clearing']['id']}",), ())
    if clearing_state in RUNNING_STATES:
        return (IdleReason.CLEARING, 'the clearing of the sessions is not done, see bin/devloop clearing status',
                (f"clearing:{story}:{notes.waits.get('since')}",), (ABOUT_CONDUCTOR,))
    return IdleReason.UNKNOWN, 'no known reason', (), ()
