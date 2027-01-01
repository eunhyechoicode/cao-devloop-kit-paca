"""The tool calls that each role made for a Story. Library only."""
from commands.story_commands.tool_calls import add_up_calls, count_tool_calls
from shared.story.records import not_recorded
from shared.story.timing import NotMeasured
from shared.team.story_sessions import used_nothing


def tool_calls_by_role(cfg, data):
    """{role: what count_tool_calls() gives, added up} of the record's `sessions`. What is not measured is a
    not_recorded(): the whole role when one of its sessions is not. One in which it used_nothing() counts as 0."""
    counts = {}
    for session in data['sessions']:
        counts.setdefault(session['role'], []).append(count_or_say_why_not(cfg, data, session))
    return {role: add_up_role(of_role) for role, of_role in counts.items()}


def count_or_say_why_not(cfg, data, session):
    try:
        return add_up_calls(cfg) if used_nothing(cfg, data, session) else count_tool_calls(cfg, session)
    except Exception as exc:  # noqa: BLE001 - the files are not the kit's; the text of the error can have a path
        return not_recorded(f'a conversation file could not be read: {type(exc).__name__}')


def add_up_role(counts):
    if why_not := first_not_recorded(counts):
        return why_not
    return {name: add_up([count[name] for count in counts]) for name in counts[0]}


def add_up(numbers):
    return first_not_recorded(numbers) or sum(numbers)


def first_not_recorded(values):
    return next((value for value in values if isinstance(value, dict) and NotMeasured.NOT_RECORDED in value), None)
