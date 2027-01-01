"""Logs on a merged Story how long each step took and by which role, when the Story is closed: one time log of Paca's
plugin Time Logging for each step and role, under the kit's own account, while `paca.time_logging` in the settings is
on. The steps are those of the table that is posted before, and their seconds are added up before they become whole
minutes. Each time log is sent only once: Paca has no key for one that is sent twice. So the record says that they are
under way before the first request, and a closed Story is refused before it gets here. A failure here stops nothing.
Library only.

`time_logs_on_board` in the record has the notes of those that Paca `confirmed`: none when the command was cut off.
"""
from commands.story_commands.story_table import PART_WORDS
from shared.paca.api import Paca, PacaError, WriteOutcome
from shared.story.records import write_record
from shared.story.timing import seconds_by_step_and_role
from shared.team.roles import agent_name


def write_time_logs(cfg, data):
    """`data` has the Story as closed already: the last entry of its history is `close`. It is written here before the
    first request, and by the caller after the last one."""
    if not cfg['paca']['time_logging']:
        return
    seconds_by = seconds_by_step_and_role(data['history'])
    if without_role := [PART_WORDS[step] for (step, role), seconds in seconds_by.items() if seconds and not role]:
        print(f"NOT_SHOWN time logs of {data['story']} on the board: the record names no role for some of the time of "
              f"{', '.join(without_role)}: that time is not logged")
    minutes_by_note = {f"{agent_name(cfg['team']['name'], role)}: {PART_WORDS[step]}": seconds // 60
                       for (step, role), seconds in seconds_by.items() if role and seconds >= 60}
    if not minutes_by_note:
        return
    confirmed, closed_on = [], data['history'][-1]['at'].partition('T')[0]
    data['time_logs_on_board'] = {'confirmed': confirmed}
    write_record(cfg, data)
    try:
        paca = Paca(cfg)
        for note, minutes in minutes_by_note.items():
            paca.log_time(data['story_id'], closed_on, minutes, note)
            confirmed.append(note)
    except PacaError as exc:
        why = ' '.join(str(exc).split())        # Paca's answer may have several lines
        print(f"NOT_SHOWN time logs of {data['story']} on the board: {why}; "
              f'{in_groups(exc, [note for note in minutes_by_note if note not in confirmed])} (no command tries again)')


def in_groups(exc, notes):
    """The time logs that Paca did not confirm: `exc` came for the first one, and the others were not sent."""
    if exc.outcome == WriteOutcome.NO_PLUGIN:
        return f"missing: {', '.join(notes)}"
    not_confirmed, *not_sent = notes
    return f'not confirmed: {not_confirmed}' + (f"; not sent: {', '.join(not_sent)}" if not_sent else '')
