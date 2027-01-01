"""Where the time of a Story went, from the history in the record: timing() gives the minutes of each step of its tasks,
measure_story() the seconds of each part of the whole Story and how often work came back, seconds_by_step_and_role()
which role worked in those seconds, and roles_with_work() which roles had work between two times. Without any I/O.
Library only.
"""
from collections import Counter, namedtuple
from datetime import datetime
from enum import StrEnum
from itertools import pairwise

from shared.story.record_questions import is_human
from shared.story.status import PullRequestStage, ReviewStage, StopReason, TaskStatus, Verdict
from shared.team.clearing_state import ClearingState
from shared.team.roles import OLD_NAMES, Lane, TeamRole

STEPS = (TaskStatus.IMPLEMENTING, TaskStatus.REVIEW, TaskStatus.FILTER, TaskStatus.FIXING)


class StoryPart(StrEnum):
    """What the time of a Story is divided into: each moment belongs to one part."""
    TEAM_PREPARATION = 'team_preparation'       # the clearing of the sessions, until the Story is opened
    IMPLEMENTING = TaskStatus.IMPLEMENTING
    FIXING = TaskStatus.FIXING
    REVIEW = TaskStatus.REVIEW
    FILTER = TaskStatus.FILTER
    BUILD_AND_TEST = 'build_and_test'           # of the pull request
    FINAL_REVIEW = 'final_review'
    WAITING_FOR_MERGE = 'waiting_for_merge'
    STOPPED = 'stopped'                         # whatever the Story was doing
    REST = 'rest'


class NotMeasured(StrEnum):
    """Why the record cannot say how long the team's preparation took."""
    NOT_RECORDED = 'not_recorded'               # the record is older than its field `clearing`
    NO_CLEARING = 'no_clearing'
    SKIPPED = ClearingState.SKIPPED


# These entries of the history begin a part, whatever the Story did before.
PART_FROM_EVENT = {'clearing': StoryPart.TEAM_PREPARATION, 'open': StoryPart.REST, 'verify': StoryPart.BUILD_AND_TEST,
                   'armed': StoryPart.WAITING_FOR_MERGE, 'merged': StoryPart.REST, 'close': StoryPart.REST}
# Who does a part that is no step of a task. For a step the `task` entry names the role.
ROLE_OF_PART = {StoryPart.BUILD_AND_TEST: TeamRole.REVIEWER_HARD, StoryPart.FINAL_REVIEW: TeamRole.CONDUCTOR}

# The time from an entry of the history to the next one: its StoryPart, the `task` entry that began the step of a task
# or None, the StopReason when the part is `stopped`, and the seconds.
Span = namedtuple('Span', 'part step_entry stop_reason seconds')


def timing(data):
    """(minutes from the first to the last entry, [{key, summary, <step>: minutes, failed}]).

    A step lasts from its `task` entry to the task's next one, so the conductor's own minutes and a
    stop in the middle count for the step they interrupted."""
    history = data.get('history') or []
    at = [datetime.strptime(e['at'], '%Y-%m-%dT%H:%M:%SZ') for e in history]
    rows = []
    for task in data.get('tasks', []):
        if is_human(task):
            continue
        row = {'key': task['key'], 'summary': task['summary'], **dict.fromkeys(STEPS, 0.0),
               'failed': [e['stage'] for e in history if e['event'] == 'review' and e.get('task') == task['key']
                          and e['verdict'] == Verdict.FAIL]}
        moves = [(when, e['status']) for when, e in zip(at, history)
                 if e['event'] == 'task' and e.get('task') == task['key']]
        for (start, status), (end, _) in zip(moves, moves[1:]):
            if status in row:
                row[status] += (end - start).total_seconds() / 60
        rows.append(row)
    return ((at[-1] - at[0]).total_seconds() / 60 if at else 0.0), rows


def measure_story(data):
    """Where the time of the Story went and how often work came back:

    total_seconds    from the start of the clearing, or else the first entry of the history, to the last entry
    part_seconds     {StoryPart: seconds}; they add up to the total. The team's preparation is a NotMeasured when the
                     record does not say when it began
    stopped_seconds  {StopReason: seconds}, only the reasons that there were; together they are the part `stopped`
    counts           see count_work()

    The record's `clearing` is what state/clearing.json had when the Story was opened: its `state` and `asked_at`, only
    the state when it was skipped, and None when there was no clearing."""
    history, not_measured = data['history'], why_preparation_is_not_measured(data)
    if not not_measured:
        history = [{'at': data['clearing']['asked_at'], 'event': 'clearing'}, *history]
    part_seconds, stopped_seconds = add_up_seconds(history)
    total_seconds = sum(part_seconds.values())
    if not_measured:
        part_seconds[StoryPart.TEAM_PREPARATION] = not_measured
    return {'total_seconds': total_seconds, 'part_seconds': part_seconds, 'stopped_seconds': stopped_seconds,
            'counts': count_work(data)}


def why_preparation_is_not_measured(data):
    """A NotMeasured, or None when the record says when the clearing began."""
    if 'clearing' not in data:
        return NotMeasured.NOT_RECORDED
    clearing = data['clearing']
    if not clearing:
        return NotMeasured.NO_CLEARING
    return NotMeasured.SKIPPED if clearing['state'] == ClearingState.SKIPPED else None


def spans_of(history):
    """Each Span. Its time goes to the open stop that began last, and without a stop to the part that the entries so far
    have led to."""
    part, step_entry, stops = StoryPart.REST, None, []
    at = [datetime.strptime(entry['at'], '%Y-%m-%dT%H:%M:%SZ') for entry in history]
    for entry, start, end in zip(history, at, at[1:]):
        part, step_entry = part_after(entry, part, step_entry)
        stops = stops_after(entry, stops)
        seconds = int((end - start).total_seconds())
        yield Span(StoryPart.STOPPED if stops else part, step_entry, stops[-1] if stops else None, seconds)


def add_up_seconds(history):
    """({StoryPart: seconds}, {StopReason: seconds})."""
    part_seconds, stopped_seconds = dict.fromkeys(StoryPart, 0), Counter()
    for span in spans_of(history):
        part_seconds[span.part] += span.seconds
        if span.part == StoryPart.STOPPED:
            stopped_seconds[span.stop_reason] += span.seconds
    return part_seconds, dict(stopped_seconds)


def seconds_by_step_and_role(history):
    """{(StoryPart, TeamRole): seconds} of the parts in which a role works. Those of one part add up to its seconds in
    measure_story(). The role is None where the `task` entry is older than its field `role`."""
    seconds = Counter()
    for span in spans_of(history):
        if span.part in STEPS:
            seconds[span.part, span.step_entry.get('role')] += span.seconds
        if span.part in ROLE_OF_PART:
            seconds[span.part, ROLE_OF_PART[span.part]] += span.seconds
    return seconds


def roles_with_work(history, start, end):
    """The roles that had work between these two times of a closed Story. None is among them when a `task` entry names no
    role for a step in that time: then it is not known who else had work. Each part in which a role works counts from its
    entry to its end, with a stop inside it, and the conductor always has work. The times are compared as the whole
    seconds that the history has."""
    start, end = (datetime.fromisoformat(time).replace(microsecond=0) for time in (start, end))
    roles, part, step_entry = {TeamRole.CONDUCTOR}, StoryPart.REST, None
    for entry, next_entry in pairwise(history):
        part, step_entry = part_after(entry, part, step_entry)
        if end < datetime.fromisoformat(entry['at']) or datetime.fromisoformat(next_entry['at']) < start:
            continue
        if part in STEPS:
            role = step_entry.get('role')
            roles.add(OLD_NAMES.get(role, role))        # a record of an older kit has the old name
        if part in ROLE_OF_PART:
            roles.add(ROLE_OF_PART[part])
    return roles


def part_after(entry, part, step_entry):
    """(the part that the Story is in after this entry, the `task` entry that began the step that is under way or
    None)."""
    event, no_step = entry['event'], (StoryPart.REST, None)
    if event in PART_FROM_EVENT:
        return PART_FROM_EVENT[event], None
    if event == 'task' and entry['status'] in STEPS:
        return StoryPart(entry['status']), entry
    if step_entry:      # an answer about the pull request may still come in: it does not end the work on a task
        ends_step = entry.get('task') == step_entry['task'] and ends_step_of_task(entry)
        return no_step if ends_step else (part, step_entry)
    if event == 'pr-result' and part != StoryPart.WAITING_FOR_MERGE:       # auto-merge stays on until it is turned off
        return part_after_result(entry), None
    if event in ('disarmed', 'switched-off') and part == StoryPart.WAITING_FOR_MERGE:
        return no_step
    return part, None


def ends_step_of_task(entry):
    """Is the task done or put back, or does it leave the team? `entry` is about the task, and begins no step."""
    return entry['event'] in ('task', 'drop-task') or entry['event'] == 'keep' and entry['field'] == 'assignees'


def part_after_result(pr_result):
    has_passed_verify = pr_result['stage'] == PullRequestStage.VERIFY and pr_result['verdict'] == Verdict.PASS
    return StoryPart.FINAL_REVIEW if has_passed_verify else StoryPart.REST


def stops_after(entry, stops):
    """The reasons of the stops that are open after this entry, the one that began last at the end: at most REFINEMENT
    and one other."""
    event, reason = entry['event'], entry.get('reason')
    if event == 'block' and reason not in stops:        # the same reason again is the same stop
        return [open_reason for open_reason in stops if StopReason.REFINEMENT in (open_reason, reason)] + [reason]
    if event == 'resume':
        return [open_reason for open_reason in stops if open_reason != reason]
    if event == 'merged':
        return [open_reason for open_reason in stops if open_reason == StopReason.REFINEMENT]
    return [] if event == 'close' else stops


def count_work(data):
    """The tasks of the team by lane, and how often work came back. A person's task is left out; the reviews of a task
    that was dropped count."""
    team_tasks = [task for task in data['tasks'] if not is_human(task)]
    persons_keys = {task['key'] for task in data['tasks'] if is_human(task)}
    tasks_by_lane = Counter(task.get('lane') for task in team_tasks)
    reviews = [entry for entry in data['history'] if entry['event'] == 'review' and entry['task'] not in persons_keys]
    failed_reviews = Counter(review['stage'] for review in reviews if review['verdict'] == Verdict.FAIL)
    failed_results = Counter(pr_result['stage'] for pr_result in data['history']
                             if pr_result['event'] == 'pr-result' and pr_result['verdict'] == Verdict.FAIL)
    return {'tasks_by_lane': {lane: tasks_by_lane[lane] for lane in Lane}, 'tasks_without_lane': tasks_by_lane[None],
            'failed_reviews': failed_reviews[ReviewStage.REVIEW], 'failed_filters': failed_reviews[ReviewStage.FILTER],
            'failed_reviews_passed_by_filter': count_failed_reviews_passed_by_filter(reviews),
            'fix_rounds': sum(task['rounds'] for task in team_tasks),
            'failed_verifies': failed_results[PullRequestStage.VERIFY],
            'failed_final_reviews': failed_results[PullRequestStage.FINAL]}


def count_failed_reviews_passed_by_filter(reviews):
    """How often the filter passed a commit of a task on which the last review had failed."""
    last_verdicts, count = {}, 0
    for review in reviews:
        commit = review['task'], review['head']
        if review['stage'] == ReviewStage.REVIEW:
            last_verdicts[commit] = review['verdict']
        elif review['verdict'] == Verdict.PASS and last_verdicts.pop(commit, None) == Verdict.FAIL:
            count += 1
    return count
