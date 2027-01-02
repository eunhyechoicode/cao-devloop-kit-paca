"""The clearing of the team's seven sessions before the next Story, for whoever hands that Story over, and for
commands/clearing.py, which brings the conductor's answer and the user's mark. Library only.

get_or_start_clearing() starts a clearing and clear_sessions() goes on with it, and both raise ClearingMustWait when it
is not safe now; use_up_skip_mark() uses the mark up when the Story is handed over; forget_last_clearing() forgets the
last clearing when no Story waits for it. clear_sessions() takes minutes, and calls the `between_steps` of its caller
all the while: only a few requests to CAO and one wait of QUIET_SECONDS lie between two of these calls.

The head of commands/clearing.py says what was seen and what is assumed of CAO here, and clearing_state.py has the file.
"""
import re
import secrets
import time

from shared.connections import QUIET_SECONDS, SESSION_TIMEOUT_SECONDS
from shared.team.clearing_state import (RUNNING_STATES, ClearingState, SessionStep, change_clearing_file,
                                        change_running_clearing, read_clearing_file)
from shared.team.record import read_team
from shared.team.roles import ROLE_ORDER, Provider, TeamRole, agent_name
from shared.cao.api import READY, CaoError, TerminalStatus
from shared.story.records import now, open_stories

# What differs between the programs: the command that empties a session.
CLEAR_COMMANDS = {Provider.CLAUDE_CODE: '/clear', Provider.CODEX: '/clear'}
ROLE_QUESTION = ('This is the kit, which has just cleared your session; it is no task. Which role do you have in the '
                 'team? Answer here, without a tool and without a message, in one line: {} and then the name of your '
                 'role, exactly as your profile gives it.')


class ClearingMustWait(RuntimeError):
    """Nothing is asked or cleared now; the message says why."""


class AnswerRefused(RuntimeError):
    """No clearing waits for this answer of the conductor."""


def why_clearing_must_wait(cfg, cao, output_generations=None, between_steps=lambda: None):
    """'' when the seven sessions may be cleared now, else the first reason why not. Takes QUIET_SECONDS: it looks at
    everything before and after them. `output_generations` is for clear_sessions(): it is filled for
    why_session_must_wait()."""
    output_generations = {} if output_generations is None else output_generations
    for seconds in (0, QUIET_SECONDS):
        time.sleep(seconds)
        if cfg.get('paused'):
            return 'the kit is paused'
        stories = open_stories(cfg)
        if stories:
            return f"{','.join(stories)} is not closed"
        team = (read_team(cfg) or {}).get('roles') or {}
        for role in ROLE_ORDER:
            between_steps()
            name = agent_name(cfg['team']['name'], role)
            reason = (why_session_must_wait(cao, name, team[role]['id'], output_generations) if role in team
                      else f'{name} is not in state/team.json')
            if reason:
                return reason
    return ''


def why_session_must_wait(cao, name, terminal_id, output_generations):
    """'' when nothing goes on in this session and nothing waits for it, else what. `output_generations` keeps for each
    agent, by its name, how much its session had printed at the first look."""
    try:                    # the inbox first: a message that is delivered after that makes the session work
        messages, terminal = cao.inbox(terminal_id, limit=100), cao.terminal(terminal_id)
    except CaoError as exc:
        if exc.status != 404:
            raise
        return f'{name} is gone'
    delivered_later = set()     # whose newer message was delivered: an older one of theirs that failed is made up for
    for message in messages:
        if message['status'] == 'pending' or (
                message['status'] == 'failed' and message['sender_id'] not in delivered_later):
            return f"{name} did not get message {message['id']} ({message['status']})"
        delivered_later.add(message['sender_id'])
    if terminal['status'] not in READY:
        return f"{name} is {terminal['status']}"
    if output_generations.setdefault(name, terminal['output_generation']) != terminal['output_generation']:
        return f'{name} is working'
    return ''


def get_or_start_clearing(cfg, cao, story):
    """The clearing before this Story: the one that runs, or a new one. While it is `asked`, the conductor has to be
    told its id. Raises ClearingMustWait when a new one is not safe."""
    with change_clearing_file(cfg) as clearing_file:
        clearing = clearing_file.get('clearing')
        if clearing and clearing['state'] in RUNNING_STATES:
            clearing['story'] = story       # another Story may be the next one by now
            return clearing
    reason = why_clearing_must_wait(cfg, cao)
    if reason:
        raise ClearingMustWait(reason)
    with change_clearing_file(cfg) as clearing_file:
        clearing_file['clearing'] = {'id': secrets.token_hex(4), 'story': story, 'state': ClearingState.ASKED,
                                     'asked_at': now(), 'sessions': {}, 'cleared': f'0/{len(ROLE_ORDER)}'}
        return clearing_file['clearing']


def take_conductor_answer(cfg, clearing_id, **values):
    """Writes the conductor's answer into the clearing that waits for it. Raises AnswerRefused when none does: then
    nothing is written."""
    with change_clearing_file(cfg) as clearing_file:
        clearing = clearing_file.get('clearing') or {}
        if (clearing.get('id'), clearing.get('state')) != (clearing_id, ClearingState.ASKED):
            raise AnswerRefused(f'no clearing {clearing_id} waits for an answer')
        clearing.update(values)


def clear_sessions(cfg, cao, between_steps=lambda: None):
    """Clears the seven sessions after the conductor's answer, or goes on with it, and returns the clearing: `cleared`,
    or `failed` with the `role` of the first agent that failed and `why`. Raises ClearingMustWait when it is not safe to
    go on now, and the error of a CAO that cannot be reached: the next call goes on. It takes minutes."""
    clearing = read_clearing_file(cfg).get('clearing') or {}
    if clearing.get('state') not in (ClearingState.SAVED, ClearingState.CLEARING):
        raise ClearingMustWait('the conductor has not answered')
    for role in ROLE_ORDER:             # the conductor first: a message is most likely to come to it
        if clearing['sessions'].get(role, {}).get('step') == SessionStep.CLEARED:
            continue
        output_generations = {}
        # Each time: the sessions before took a while.
        reason = why_clearing_must_wait(cfg, cao, output_generations, between_steps)
        if reason:
            raise ClearingMustWait(reason)
        why = clear_one_session(cfg, cao, clearing, role, read_team(cfg)['roles'][role], output_generations,
                                between_steps)
        if why:
            return change_running_clearing(cfg, state=ClearingState.FAILED, role=role, why=why)
        write_session_step(cfg, clearing, role, SessionStep.CLEARED)
    return change_running_clearing(cfg, state=ClearingState.CLEARED)


def write_session_step(cfg, clearing, role, session_step, **values):
    """Keeps that a session is at this step now."""
    sessions = {**clearing['sessions'], role: {'step': session_step, 'at': now(), **values}}
    cleared_count = sum(session['step'] == SessionStep.CLEARED for session in sessions.values())
    clearing.update(change_running_clearing(cfg, state=ClearingState.CLEARING, sessions=sessions,
                                            cleared=f'{cleared_count}/{len(ROLE_ORDER)}'))


def clear_one_session(cfg, cao, clearing, role, agent, output_generations, between_steps):
    """'' when this session was emptied and its agent named its role, else why not."""
    try:
        session = clearing['sessions'].get(role, {})
        if session.get('step') != SessionStep.EMPTY:
            last_active = cao.terminal(agent['id'])['last_active']
            if session.get('active') in (None, last_active):
                # Its answer has to be the last thing the conductor did: what came later was not saved.
                saved_line = re.compile(rf"^\W*SAVED {clearing['id']}\W*\Z", re.MULTILINE)
                if role == TeamRole.CONDUCTOR and not saved_line.search(cao.last_message(agent['id'])):
                    with change_clearing_file(cfg) as clearing_file:
                        del clearing_file['clearing']
                    raise ClearingMustWait('the conductor did something after its answer: it has to be asked again')
                between_steps()
                # Once more: why_clearing_must_wait() looked at the others after it.
                reason = why_session_must_wait(cao, agent_name(cfg['team']['name'], role), agent['id'],
                                               output_generations)
                if reason:
                    raise ClearingMustWait(reason)
                write_session_step(cfg, clearing, role, SessionStep.SENDING, active=last_active)
                cao.type_in(agent['id'], CLEAR_COMMANDS[agent['provider']])
            if not wait_until_ready(cao, agent['id'], lambda terminal_status: terminal_status == TerminalStatus.IDLE,
                                    between_steps):
                return f'no sign within {SESSION_TIMEOUT_SECONDS} seconds that the session was emptied'
            write_session_step(cfg, clearing, role, SessionStep.EMPTY)
        cao.type_in(agent['id'], ROLE_QUESTION.format(clearing['id']))
        role_line = re.compile(rf"^\W*{clearing['id']}\s+{role}\W*$", re.MULTILINE | re.IGNORECASE)
        if not wait_until_ready(cao, agent['id'], lambda _: role_line.search(cao.last_message(agent['id'])),
                                between_steps):
            return f'did not name its role within {SESSION_TIMEOUT_SECONDS} seconds'
    except CaoError as exc:
        if exc.status == 0:
            raise
        return f'CAO answered {exc.status}'     # not its text: that may quote the session
    return ''


def wait_until_ready(cao, terminal_id, is_done, between_steps):
    """Waits, SESSION_TIMEOUT_SECONDS at most, until the session is ready and is_done() says yes to the status of its
    terminal. Did that come in time?"""
    output_generation_before = None
    for _ in range(SESSION_TIMEOUT_SECONDS // QUIET_SECONDS):
        between_steps()
        terminal = cao.terminal(terminal_id)
        terminal_status, output_generation = terminal['status'], terminal['output_generation']
        if terminal_status in READY and output_generation == output_generation_before and is_done(terminal_status):
            return True
        output_generation_before = output_generation
        time.sleep(QUIET_SECONDS)
    return False


def set_skip_mark(cfg, by):
    """The user's mark: the next Story goes without a clearing."""
    with change_clearing_file(cfg) as clearing_file:
        clearing_file['skip'] = {'by': by, 'at': now()}


def use_up_skip_mark(cfg, story):
    """At the hand-over of a Story: the mark of `skip`, or None. It is gone then, and with it a clearing that runs.
    `skipped` stays for this Story, which may have to be handed over again."""
    with change_clearing_file(cfg) as clearing_file:
        if 'skip' in clearing_file:
            clearing_file['clearing'] = {'id': '-', 'story': story, 'state': ClearingState.SKIPPED,
                                         'cleared': f'0/{len(ROLE_ORDER)}'}
        return clearing_file.pop('skip', None)


def forget_last_clearing(cfg):
    """No Story waits for the last clearing any more: the next Story gets one of its own."""
    if 'clearing' in read_clearing_file(cfg):
        with change_clearing_file(cfg) as clearing_file:
            clearing_file.pop('clearing', None)
