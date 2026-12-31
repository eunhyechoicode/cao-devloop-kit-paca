"""The finished Stories of this machine side by side, for devloop story stats --all: those closed as merged, in the
order in which they started. Each is made from its values_of_record(). Library only."""
from datetime import datetime, timedelta
from statistics import median

from commands.story_commands.story_table import in_minutes, in_words, values_of_record
from shared.clock import time_text
from shared.story.records import records
from shared.story.status import StoryState
from shared.story.timing import StoryPart, measure_story


def finished_stories(cfg):
    return sorted((data for data in records(cfg).values() if data['state'] == StoryState.MERGED), key=started_at)


def started_at(data):
    """When the total time of its values begins: that ends with the last entry of the history."""
    return read_time(data['history'][-1]['at']) - timedelta(0, measure_story(data)['total_seconds'])     # days, seconds


def read_time(text):
    return datetime.strptime(text, '%Y-%m-%dT%H:%M:%SZ')


def compare_finished_stories(cfg):
    stories = finished_stories(cfg)
    if not stories:
        return 'NO_FINISHED_STORIES'
    values = [values_of_record(data) for data in stories]
    totals = [story['total_seconds'] for story in values]
    return '\n'.join([
        'Time in minutes', *map(story_line, values),
        f'total time of {len(stories)} finished Stories: median {in_minutes(median(totals))}, '
        f'from {in_minutes(min(totals))} to {in_minutes(max(totals))}',
        span_line(stories)])


def span_line(stories):
    """From the first start to the last merge. A Story that was closed with the board off may name no merge."""
    merges = [data['merged']['at'] for data in stories if (data.get('merged') or {}).get('at')]
    if not merges:
        return 'from the first start to the last merge: not measured (no record names its merge)'
    start, last_merge = started_at(stories[0]), max(map(read_time, merges))
    without_merge = len(stories) - len(merges)
    return (f'from the first start, {time_text(start)}, to the last merge, {time_text(last_merge)}: '
            f'{in_minutes((last_merge - start).total_seconds())}'
            + (f' ({without_merge} of the Stories name no merge)' if without_merge else ''))


def story_line(values):
    recorded = {'team preparation': values['part_seconds'][StoryPart.TEAM_PREPARATION], 'size': values['size'],
                'settings': values['settings']}
    lacks = [name for name, value in recorded.items() if lacks_a_value(value)]
    return (f"{values['story']}: total {in_minutes(values['total_seconds'])}, "
            f"changed lines {in_words(changed_lines(values['size']))}, fix rounds {values['counts']['fix_rounds']}"
            + (f"; its record lacks: {', '.join(lacks)}" if lacks else ''))


def changed_lines(size):
    """The lines added and removed together, or the one of the two that is not measured."""
    lines = size['additions'], size['deletions']
    return next((number for number in lines if lacks_a_value(number)), None) or sum(lines)


def lacks_a_value(value):
    """Is it, or something in it, not measured?"""
    return isinstance(value, dict) and ('not_measured' in value or any(map(lacks_a_value, value.values())))
