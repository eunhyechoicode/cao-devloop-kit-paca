"""Writes the numbers of a merged Story into its custom fields on the board when it is closed: those for which
`paca.custom_fields` in the settings names a field. They come from the same story_values() as the table that is posted
before. A failure here stops nothing, and no later command makes up for it. The record keeps no mark of this write, as a
second one sets the same values. Library only."""
from commands.story_commands.story_table import in_minutes, in_words
from shared.paca.api import Paca, PacaError
from shared.paca.story_numbers import StoryNumber, why_no_number_field
from shared.story.records import write_record
from shared.team.roles import TeamRole


def write_story_numbers(cfg, data, values):
    """`data` has the Story as closed already, and `values` are its story_values()."""
    fields = {number: key for number in StoryNumber if (key := cfg['paca']['custom_fields'][number])}
    if not fields:
        return
    write_record(cfg, data)     # with the comment of the table, should this command be cut off from here on
    numbers, not_shown = numbers_of_story(values), {}
    try:
        paca = Paca(cfg)
        not_shown = why_not_written(fields, paca.fields(), numbers)
        to_write = {key: numbers[number] for number, key in fields.items() if number not in not_shown}
        if to_write:
            paca.set_custom_fields(data['story_id'], to_write)
    except PacaError as exc:
        why = ' '.join(str(exc).split())        # Paca's answer may have several lines
        not_shown = {**dict.fromkeys(fields, f'missing or not confirmed: {why}'), **not_shown}
    if not_shown:
        print(f"NOT_SHOWN paca.custom_fields of {data['story']} on the board: {each_reason_once(not_shown)} "
              '(no command tries again)')


def numbers_of_story(values):
    """{StoryNumber: the number as the table writes it, or {'not_measured': the reason}}."""
    counts, model_tokens = values['counts'], values['model_tokens']
    return {StoryNumber.TOTAL_MINUTES: float(in_minutes(values['total_seconds'])),
            StoryNumber.ESTIMATED_COST: add_up_roles(model_tokens, 'estimated_cost', model_tokens),
            StoryNumber.FIX_ROUNDS: counts['fix_rounds'],
            StoryNumber.FAILED_FINAL_REVIEWS: counts['failed_final_reviews'],
            StoryNumber.FAILED_VERIFIES: counts['failed_verifies'],
            StoryNumber.DEVELOPER_TOOL_CALLS: add_up_roles(values['tool_calls'], 'calls',
                                                           (TeamRole.DEVELOPER, TeamRole.DEVELOPER_HARD))}


def add_up_roles(by_role, name, roles):
    """The sum of the value of this name over these roles. When one of them has none, that is the reason for all."""
    if 'not_measured' in by_role:
        return by_role
    values = []
    for role in roles:
        value = by_role[role] if 'not_measured' in by_role[role] else by_role[role][name]
        if isinstance(value, dict):
            return {'not_measured': f"{role}: {value['not_measured']}"}
        values.append(value)
    # sum() corrects the float errors that `+=` adds up. Two decimals, as a cost has in the table; a count has none.
    return round(sum(values), 2)


def why_not_written(fields, project_fields, numbers):
    """{StoryNumber: the reason} of each one in `fields`, {StoryNumber: field key}, that cannot be written."""
    keys, reasons = list(fields.values()), {}
    for number, key in fields.items():
        same = 'another number names the same field' if keys.count(key) > 1 else ''
        not_measured = in_words(numbers[number]) if isinstance(numbers[number], dict) else ''
        if why := same or why_no_number_field(key, project_fields) or not_measured:
            reasons[number] = why
    return reasons


def each_reason_once(not_shown):
    numbers_by_reason = {}
    for number, why in not_shown.items():
        numbers_by_reason.setdefault(why, []).append(number)
    return '; '.join(f"{', '.join(numbers)}: {why}" for why, numbers in numbers_by_reason.items())
