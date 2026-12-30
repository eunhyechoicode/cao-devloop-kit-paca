"""Which Story may go to the conductor now, and why each other one may not. Library only.

choose_next_story() looks at the board in Paca, at this machine's records and list of Stories, and at GitHub. It writes
nothing and takes no lock: whoever hands the Story over checks the list again, under its lock (Claims.check).

It looks at the Stories in Backlog and Todo that are assigned to the conductor. Who created or changed one plays no
part. A Story is chosen when it may start (not_admitted() in shared/story/admission.py, the rule of `devloop story
open`), has no record, branch or pull request yet, and no other Story is open here or was handed over. Of several, the
one with the highest importance is chosen, then the one with the lowest number. In Paca v0.24.0 a higher importance is
more important.

Paca refuses a link that would close a circle of blockers. One that is there all the same is found through any
unfinished blockers, waiting Stories or not, because no Story in it would ever start.
"""
from collections import namedtuple

from shared.story.admission import STARTS, not_admitted, unfinished
from shared.story.story_on_board import find_shortest_path
from shared.paca.api import PacaError  # noqa: E402
from shared.paca.roles import check_roles  # noqa: E402
from shared.paca.statuses import BoardStatus
from shared.team.roles import TeamRole
from shared.story.claims import Claims, Refused
from shared.story.records import record_of, records  # noqa: E402
from shared.settings_check import check_paca

# `story` as shared/paca/api.py gives it, or None; `skipped_stories` holds a SkippedStory for each other waiting Story.
# A `problem` says what could not be read: then there is no story, and nothing is known about the others.
Choice = namedtuple('Choice', 'story skipped_stories problem')
SkippedStory = namedtuple('SkippedStory', 'key reason needs_person')  # a person has to act; else the Story only waits


class GitHubUnreadable(RuntimeError):
    """GitHub gave no answer about a Story; the message is the `problem` of the Choice."""


def choose_next_story(cfg, paca, gh):
    """The Choice of this moment. `paca` is a Paca, `gh` a GitHubApp."""
    empty_settings = check_paca(cfg)[1]
    if empty_settings:   # an empty name for Done would be the status of a blocker that the key may not read
        return Choice(None, [], empty_settings[0])
    try:
        return choose_from_waiting_stories(cfg, paca, gh)
    except (PacaError, Refused, GitHubUnreadable) as exc:
        return Choice(None, [], str(exc))


def choose_from_waiting_stories(cfg, paca, gh):
    skipped_stories, startable_stories, next_story = [], [], None
    members = paca.members()
    check_roles(cfg['paca']['members'], members)
    waiting_stories = read_waiting_stories(cfg, paca)
    local_records, active_story_keys = records(cfg), Claims(cfg).busy()
    for story in waiting_stories:
        skipped = why_it_may_not_start(cfg, story, members, local_records, active_story_keys)
        if skipped:
            skipped_stories.append(skipped)
        else:
            startable_stories.append(story)

    blockers = paca.blockers_through([s['id'] for s in startable_stories], cfg['paca']['statuses'][BoardStatus.DONE])
    task_keys = {t['id']: t['key'] for tasks in (startable_stories, *blockers.values()) for t in tasks}
    blocked_by = {task_id: [b['id'] for b in unfinished(cfg, tasks)] for task_id, tasks in blockers.items()}
    for story in startable_stories:
        skipped = (why_it_is_blocked(cfg, story, members, blockers, blocked_by, task_keys)
                   or why_it_is_not_next(story, active_story_keys, next_story, gh))
        if skipped:
            skipped_stories.append(skipped)
        else:
            next_story = story
    return Choice(next_story, skipped_stories, '')


def read_waiting_stories(cfg, paca):
    """The Stories that are assigned to the conductor and wait, the one that comes first at the front."""
    conf = cfg['paca']
    waiting_stories = paca.tasks([conf['statuses'][k] for k in STARTS], [conf['members'][TeamRole.CONDUCTOR]],
                                 [conf['types']['story']])
    return sorted(waiting_stories, key=lambda s: (-s['importance'], s['number']))


def why_it_may_not_start(cfg, story, members, local_records, active_story_keys):
    """The SkippedStory with the first reason that holds, or None. Its blockers are not looked at yet."""
    record_key = record_of(local_records, story['key'], story['id'])
    if record_key in active_story_keys:
        return SkippedStory(story['key'], f'it is open here as {record_key}', needs_person=False)
    if record_key:
        reason = f'it already ran here as {record_key}: new work needs a new Story'
        return SkippedStory(story['key'], reason, needs_person=True)
    reason = not_admitted(cfg, story, members, [])
    if reason:
        return SkippedStory(story['key'], reason, needs_person=True)
    return None


def why_it_is_blocked(cfg, story, members, blockers, blocked_by, task_keys):
    """The SkippedStory of a Story that its blockers hold back, or None. `blocked_by` has the ids of the unfinished
    blockers of each task."""
    circular_blocking = find_circular_blocking(blocked_by, story['id'])
    if circular_blocking:
        way = ' waits for '.join(task_keys[task_id] for task_id in circular_blocking)
        return SkippedStory(story['key'], f'its blockers form a circle: {way}', needs_person=True)
    reason = not_admitted(cfg, story, members, blockers[story['id']])
    if reason:      # a blocker that the key may not read never becomes Done here
        return SkippedStory(story['key'], reason, needs_person=any(not task_keys[b] for b in blocked_by[story['id']]))
    return None


def why_it_is_not_next(story, active_story_keys, next_story, gh):
    """The SkippedStory of a Story that could start but does not go to the conductor now, or None: it is the next one.
    GitHub is asked last, so only about a Story that nothing else holds back."""
    if active_story_keys:
        reason = f"{', '.join(active_story_keys)} is open here or was handed over: one Story at a time"
        return SkippedStory(story['key'], reason, needs_person=False)
    if next_story:
        return SkippedStory(story['key'], f"{next_story['key']} comes first", needs_person=False)
    try:
        github_work = find_existing_github_work(gh, story['key'])
    except Exception as exc:  # noqa: BLE001 - whatever it is, GitHub was not read
        raise GitHubUnreadable(f'GitHub cannot be read: {type(exc).__name__}: {exc}') from exc
    if github_work:
        return SkippedStory(story['key'], f'GitHub already has {github_work} for it', needs_person=True)
    return None


def find_circular_blocking(blocked_by, task_id):
    """The way from a task through its blockers back to itself, with both ends, or None."""
    for blocker_id in blocked_by[task_id]:
        path = find_shortest_path(blocked_by, blocker_id, task_id)
        if path is not None:
            return [task_id, blocker_id, *path]
    return None


def find_existing_github_work(gh, key):
    """A branch or a pull request, of any state, that this Story already has on GitHub, or None."""
    refs = gh.get(f'git/matching-refs/heads/story/{key}-')
    if not isinstance(refs, list):   # an answer without a body is None, and not the empty list of GitHub
        raise ValueError('no list of branches')
    if refs:
        return 'the branch ' + refs[0]['ref'].split('refs/heads/', 1)[-1]
    for pull_request in gh.get('pulls?state=all&per_page=100', paginate=True):
        if pull_request['head']['ref'].startswith(f'story/{key}-'):
            return f"pull request #{pull_request['number']}"
    return None
