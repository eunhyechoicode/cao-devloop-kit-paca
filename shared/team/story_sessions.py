"""Which session of Claude Code or Codex worked for a Story: `sessions` in its record. Library only.

Each role gets an entry when the Story is opened, and one more each time that `devloop team up` starts its agent while
the Story is open. An entry has the `role`, the `provider`, the `session_id`, the `start` and the `end`, which is None
until the next entry of the role begins or the Story is closed. One of an agent that was started has its `model` and its
`effort` too; those of the opening stand in the `settings` of the record. The id is known from the
conversation files. While none fits, or more than one does, the reason stands in its place, and the closing looks once
more.

A failure here is never one of the command: a Story is opened and closed, and an agent is started, all the same.
"""
import os
from collections import Counter
from datetime import datetime
from functools import partial

from shared.clock import time_text_with_milliseconds, utcnow
from shared.story.records import not_recorded, open_stories, records_locked, write_record
from shared.story.timing import roles_with_work
from shared.team.clearing_state import ClearingState, read_clearing_file
from shared.team.conversation_files import raise_for_unreadable_line, read_conversations
from shared.team.record import read_team
from shared.team.roles import ROLE_ORDER

NO_FILE_FITS = 'no conversation file fits'      # the one reason with which used_nothing() can be true


def sessions_at_open(cfg, story):
    """An entry for each role, with the session whose file was written to last."""
    opened_at, cleared_at = time_text_with_milliseconds(utcnow()), read_cleared_times(cfg, story)
    agents = (read_team(cfg) or {}).get('roles') or {}
    sessions = [new_session(role, agents.get(role, {}).get('provider') or cfg['team'][role]['provider'],
                            cleared_at.get(role, opened_at)) for role in ROLE_ORDER]
    match_sessions(cfg, sessions, sessions, lambda _, conversations: written_to_last(conversations))
    return sessions


def keys_of_open_stories(cfg):
    """To be read before an agent is started. In a Story that is opened later, the entry of the opening is for it."""
    try:
        return list(open_stories(cfg))
    except Exception:  # noqa: BLE001 - whatever it is, the agent has to be started
        return []


def add_session_to_open_story(cfg, role, start, open_before):
    """The agent of this role was started; `start`, and the keys of the Stories that were open, were taken just before.
    A record from before there were entries gets none, nor does one that cannot be read."""
    try:
        with records_locked(cfg):
            for key, data in open_stories(cfg).items():
                if key in open_before and (sessions := data.get('sessions')):
                    add_session(cfg, sessions, role, time_text_with_milliseconds(start))
                    write_record(cfg, data)
    except Exception:  # noqa: BLE001 - whatever it is, the other agents have to be started
        pass


def add_session(cfg, sessions, role, start):
    before = [session for session in sessions if session['role'] == role][-1]
    before['end'] = start
    spec = cfg['team'][role]
    session = {**new_session(role, spec['provider'], start),
               'model': spec['model'], 'effort': spec.get('effort') or 'model default'}    # as in settings_at_open()
    sessions.append(session)
    match_sessions(cfg, sessions, [session], partial(fitting_in_time, sessions))


def end_sessions(cfg, data):
    """The Story is closed: each entry has an end from now on. One without a session is tried once more."""
    sessions, closed_at = data.get('sessions') or [], time_text_with_milliseconds(utcnow())
    for session in sessions:
        session['end'] = session['end'] or closed_at
    match_sessions(cfg, sessions, [session for session in sessions if not is_matched(session)],
                   partial(fitting_in_time, sessions))


def new_session(role, provider, start):
    return {'role': role, 'provider': provider, 'session_id': None, 'start': start, 'end': None}


def is_matched(session):
    return isinstance(session['session_id'], str)


def used_nothing(cfg, data, session):
    """Is it known that the role did nothing in the time of this entry of the record's `sessions`? Only when its files
    could be read and none fits, and the record has no work of the role in that time. And only once the Story is closed:
    each entry has an end then, and its conversation was looked for once more."""
    if session['session_id'] != not_recorded(NO_FILE_FITS) or not all(entry['end'] for entry in data['sessions']):
        return False
    if session['role'] not in cfg['team']:      # the settings name no folder of it: that is not known
        return False
    if shares_its_folder(cfg, data['sessions'], session):
        return False
    return not {session['role'], None} & roles_with_work(data['history'], session['start'], session['end'])


def shares_its_folder(cfg, sessions, session):
    """Does another role with the same provider work in the folder of this one? Then the other may have got its
    conversation."""
    folder_of = lambda entry: os.path.realpath(cfg['team'][entry['role']]['workdir'])
    return any(other['role'] != session['role'] and other['provider'] == session['provider']
               and folder_of(other) == folder_of(session) for other in sessions)


def read_cleared_times(cfg, story):
    """{role: when its session was cleared} from the clearing for this Story, when that is finished."""
    clearing = read_clearing_file(cfg).get('clearing') or {}
    if clearing.get('story') != story or clearing.get('state') != ClearingState.CLEARED:
        return {}
    return {role: step['at'] for role, step in clearing['sessions'].items() if isinstance(step, dict) and 'at' in step}


def match_sessions(cfg, sessions, to_match, find_fitting):
    """Gives each entry of `to_match`, which are among `sessions`, its session id or the reason why it has none.
    find_fitting(session, conversations) says which conversations fit an entry. Two roles that work in one folder
    cannot be told apart by it: then neither gets the session."""
    taken = {session['session_id'] for session in sessions if is_matched(session)}
    for session in to_match:
        session['session_id'] = find_session_id(cfg, session, taken, find_fitting)
    times_found = Counter(session['session_id'] for session in to_match if is_matched(session))
    for session in to_match:
        if is_matched(session) and times_found[session['session_id']] > 1:
            session['session_id'] = not_recorded('its conversation file fits another role too')


def find_session_id(cfg, session, taken, find_fitting):
    workdir = cfg['team'][session['role']]['workdir']
    if not workdir:
        return not_recorded('the settings name no working folder for this role')
    try:
        fitting = find_fitting(session, read_conversations(cfg, session['provider'], workdir))
        ids = [conversation.session_id for conversation in fitting if conversation.session_id not in taken]
        if not ids:
            raise_for_unreadable_line(cfg, session['provider'], workdir)
    except Exception as exc:  # noqa: BLE001 - the files are not the kit's; the text of the error can have a path
        return not_recorded(f'the conversation files could not be read: {type(exc).__name__}')
    if not ids:
        return not_recorded(NO_FILE_FITS)
    return ids[0] if len(ids) == 1 else not_recorded('more than one conversation file fits')


def written_to_last(conversations):
    """More than one only when they were written to at the same moment."""
    last = max((conversation.last_written for conversation in conversations), default=None)
    return [conversation for conversation in conversations if conversation.last_written == last]


def fitting_in_time(sessions, session, conversations):
    """What was written to from the start of the entry on, and began before its end. A later entry than the one that its
    role got at the opening is of a new agent: what began before its start is not for it."""
    start, end = (time and datetime.fromisoformat(time) for time in (session['start'], session['end']))
    in_time = [conversation for conversation in conversations
               if start <= conversation.last_written and (not end or conversation.began < end)]
    if session is next(first for first in sessions if first['role'] == session['role']):
        return in_time
    return [conversation for conversation in in_time if start <= conversation.began]
