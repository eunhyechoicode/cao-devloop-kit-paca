"""What a Story took, from its record: story_values() for a program, and build_story_table() for a person, as plain text
without Markdown. Library only."""
from commands.story_commands.model_tokens_by_role import model_tokens_by_role
from commands.story_commands.tool_calls_by_role import tool_calls_by_role
from shared.story.records import not_recorded
from shared.story.timing import NotMeasured, StoryPart, measure_story
from shared.team.roles import Lane, TeamRole, agent_name

STORY_VALUES_VERSION = 6    # of the form of story_values(): a program that reads it looks here first

# The words of the table, in its order.
PART_WORDS = {
    StoryPart.IMPLEMENTING: 'writing', StoryPart.FIXING: 'fixing', StoryPart.REVIEW: 'review',
    StoryPart.FILTER: StoryPart.FILTER.value, StoryPart.BUILD_AND_TEST: 'build and test of the pull request',
    StoryPart.FINAL_REVIEW: 'final review', StoryPart.WAITING_FOR_MERGE: 'waiting for the merge',
    StoryPart.STOPPED: 'stopped', StoryPart.TEAM_PREPARATION: 'team preparation', StoryPart.REST: 'the rest'}
COUNT_WORDS = {
    'tasks_without_lane': 'tasks without a lane', 'failed_reviews': 'failed reviews',
    'failed_filters': 'failed filters', 'fix_rounds': 'fix rounds', 'failed_verifies': 'failed verifies',
    'failed_final_reviews': 'change requests of the final review',
    'failed_reviews_passed_by_filter': 'failed reviews that the filter turned into a pass'}
SIZE_WORDS = {'additions': 'lines added', 'deletions': 'lines removed', 'changed_files': 'files changed'}
MODEL_TOKENS_WORDS = {'input': 'input', 'cache_write_5m': 'cache writes for 5 minutes',
                      'cache_write_1h': 'cache writes for 1 hour', 'cache_read': 'cache reads', 'output': 'output'}
REASON_WORDS = {NotMeasured.NOT_RECORDED: 'the record is older than this value',
                NotMeasured.NO_CLEARING: 'there was no clearing before the Story',
                NotMeasured.SKIPPED: 'the clearing before the Story was skipped'}


def story_values(cfg, data):
    """Each value of the table. One that is not measured is {'not_measured': the reason}."""
    sessions = data.get('sessions')
    return {**values_of_record(data),
            'model_tokens': with_reasons(model_tokens_by_role(cfg, data) if sessions else older_record()),
            'tool_calls': with_reasons(tool_calls_by_role(cfg, data) if sessions else older_record())}


def older_record():
    return not_recorded(REASON_WORDS[NotMeasured.NOT_RECORDED])


def values_of_record(data):
    """Those that the record has: no conversation file is read for them."""
    older = older_record()
    no_size = older if data.get('merged') else not_recorded('the Story is not merged')
    return with_reasons({
        'version': STORY_VALUES_VERSION, 'story': data['story'], **measure_story(data),
        'size': data.get('merged_size') or dict.fromkeys(SIZE_WORDS, no_size),
        'settings': data.get('settings') or dict.fromkeys(('kit_commit', 'team', 'agent_tools'), older),
        'settings_changes': settings_changes(data)})


def settings_changes(data):
    """Each start of an agent during the Story with another provider, model or effort than its role had before, as far
    as the record has them. An entry of `sessions` without a model is of the opening or of an older kit."""
    team, before, changes = (data.get('settings') or {}).get('team') or {}, {}, []
    for session in data.get('sessions') or []:
        role = session['role']
        known = before.setdefault(role, {'provider': session['provider'], **team.get(role, {})})
        if 'model' not in session:
            continue
        started_with = {name: session[name] for name in ('provider', 'model', 'effort')}
        if any(known.get(name, value) != value for name, value in started_with.items()):
            changes.append({'role': role, 'at': session['start'], **started_with})
        before[role] = started_with
    return changes


def with_reasons(value):
    """The same with one form for what is not measured, in place of the two that timing.py and the record have."""
    if isinstance(value, NotMeasured):
        return {'not_measured': REASON_WORDS[value]}
    if not isinstance(value, dict):
        return value
    if NotMeasured.NOT_RECORDED in value:
        return {'not_measured': value[NotMeasured.NOT_RECORDED]}
    return {key: with_reasons(inner) for key, inner in value.items()}


def build_story_table(cfg, values):
    """`values` are those of story_values()."""
    settings = {**values['settings'], 'team': with_agent_names(cfg, values['settings']['team'])}
    return '\n'.join(['Time in minutes', *time_lines(values), 'Counts', *count_lines(values['counts']),
                      'Size of the pull request',
                      *(f'  {word}: {in_words(values["size"][field])}' for field, word in SIZE_WORDS.items()),
                      'Model tokens', *model_tokens_lines(with_agent_names(cfg, values['model_tokens'])),
                      'Tool calls', *tool_calls_lines(with_agent_names(cfg, values['tool_calls'])),
                      'Settings at the start', *settings_lines(settings),
                      *(settings_change_line({**change, 'role': agent_name(cfg['team']['name'], change['role'])})
                        for change in values['settings_changes'])])


def with_agent_names(cfg, by_role):
    """The same with the name of each agent in place of its role. `not_measured` is no role and stays."""
    return {agent_name(cfg['team']['name'], key) if key in TeamRole else key: value for key, value in by_role.items()}


def time_lines(values):
    lines = [f"  total: {in_minutes(values['total_seconds'])}"]
    for part, word in PART_WORDS.items():
        lines.append(f"  {word}: {in_words(values['part_seconds'][part], in_minutes)}")
        if part == StoryPart.STOPPED:
            lines += [f'    {reason}: {in_minutes(seconds)}' for reason, seconds in values['stopped_seconds'].items()]
    return lines


def count_lines(counts):
    return [*(f"  tasks in the {lane} lane: {counts['tasks_by_lane'][lane]}" for lane in Lane),
            *(f'  {word}: {counts[name]}' for name, word in COUNT_WORDS.items())]


def model_tokens_lines(by_role):
    roles = {'each role': by_role} if 'not_measured' in by_role else by_role
    lines = []
    for role, values in roles.items():
        lines.append(f'  {role}: {in_words(values, numbers_of_model_tokens)}')
        if 'not_measured' not in values:
            lines.append(f"    estimated cost: {in_words(values['estimated_cost'], '{:.2f}'.format)}")
    return lines


def numbers_of_model_tokens(values):
    return ', '.join(f'{word} {values[kind]}' for kind, word in MODEL_TOKENS_WORDS.items())


def tool_calls_lines(by_role):
    roles = {'each role': by_role} if 'not_measured' in by_role else by_role
    return [f'  {role}: {in_words(values, numbers_of_tool_calls)}' for role, values in roles.items()]


def numbers_of_tool_calls(values):
    return ', '.join(f"{name.replace('_', ' ')} {in_words(value)}" for name, value in values.items())


def settings_lines(settings):
    team = settings['team']
    agents = {'each role': team} if 'not_measured' in team else team
    return [f"  commit of the kit: {in_words(settings['kit_commit'])}",
            *(f'  model and effort of {role}: {in_words(agent, model_and_effort)}' for role, agent in agents.items()),
            f"  agent tools: {in_words(settings['agent_tools'], lambda tools: ', '.join(tools) or 'none')}"]


def settings_change_line(change):
    return f"Settings of {change['role']} from {change['at']} on: {change['provider']}, {model_and_effort(change)}"


def in_words(value, write=str):
    """The value as `write` writes it, or why it is not measured."""
    if isinstance(value, dict) and 'not_measured' in value:
        return f"not measured ({value['not_measured']})"
    return write(value)


def in_minutes(duration):
    return f'{duration / 60:.1f}'


def model_and_effort(agent):
    return f"{agent['model']}, {agent['effort']}"
