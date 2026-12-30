"""Gets what the merge gate decides from: the pull request on GitHub and the Story on the board, as they are now."""
import sys

from shared.paca.api import PacaError
from shared.story.compare_subtasks import compare_links
from shared.story.read_board import StoryLost, read_subtasks_and_status
from shared.story.record_questions import is_human
from shared.story.records import read_record
from shared.story.status import TaskStatus
from shared.story.story_on_board import compare_story
from shared.settings import board_on


def story_pull(cfg, story_key):
    """The Story's pull request as GitHub shows it now, or None when it has none."""
    from shared.github.api import GitHubApp
    n = read_record(cfg, story_key).get('pr')
    return GitHubApp(cfg).get(f'pulls/{n}') if n else None


def fetch_facts(cfg, gh, story):
    """The facts that decide() takes, by its names for them. Of a pull request that is not open nothing else is
    asked."""
    from shared.github.approvals import review_facts
    number = story['pr']
    pr = gh.get(f'pulls/{number}')
    if pr.get('state') != 'open':
        return {'pr': pr, 'commits': [], 'reviews': [], 'comments': [], 'check_runs': [], 'combined_status': {},
                'branch': {}, 'task_statuses': {}, 'bot_login': gh.bot_login}
    head = pr['head']['sha']
    facts = {'pr': pr}
    facts['commits'] = gh.get(f'pulls/{number}/commits', paginate=True)
    facts['reviews'] = gh.get(f'pulls/{number}/reviews', paginate=True)
    facts['comments'] = gh.get(f'issues/{number}/comments', paginate=True)
    facts['label_events'] = gh.get(f'issues/{number}/events', paginate=True)
    facts['check_runs'] = gh.get(f'commits/{head}/check-runs?per_page=100').get('check_runs', [])
    facts['combined_status'] = gh.get(f'commits/{head}/status')
    facts['branch'] = gh.get(f"branches/{cfg['base_branch']}")
    facts['task_statuses'] = fetch_task_statuses(gh, story)
    facts['unreviewed'] = unreviewed_ranges(comparer(gh), cfg['base_branch'], story.get('tasks', []),
                                            facts['commits'], head)
    facts['review_decision'], facts['app_counts'] = review_facts(gh, number, head)
    facts['files'] = gh.get(f'pulls/{number}/files?per_page=100', paginate=True)
    facts['bot_login'] = gh.bot_login
    facts['link_holds'] = board_differences(cfg, story)
    return facts


def fetch_task_statuses(gh, story):
    """{last commit of a task: {name of a commit status on it: its state}}"""
    task_statuses = {}
    for task in story.get('tasks', []):
        sha = task.get('head')
        if sha and sha not in task_statuses:
            combined_status = gh.get(f'commits/{sha}/status')
            task_statuses[sha] = {status['context']: status['state'] for status in combined_status.get('statuses', [])}
    return task_statuses


def unreviewed_ranges(compare, base_branch, tasks, commits, head):
    """[(commit the range starts after, files changed in it)], newest first: the parts of the pull
    request that lie outside base..head of every done AI task. compare(a, b) returns the files
    changed from a to b and their common ancestor. Works back from the head, so a later task whose
    base reaches further back also covers what an earlier one left out."""
    place = {c.get('sha'): i for i, c in enumerate(commits)}
    done = [t for t in tasks if not is_human(t) and t.get('status') == TaskStatus.DONE
            and t.get('base') and t.get('head') in place]
    out, start = [], head
    for task in sorted(done, key=lambda t: place[t['head']], reverse=True):
        if place[task['head']] < place.get(start, -1):
            out.append((task['head'], compare(task['head'], start)[0]))
            start = task['head']
        if place.get(task['base'], -1) < place.get(start, -1):
            start = task['base']
    files, origin = compare(base_branch, start)   # nothing, when the first base is on the base branch
    return out + [(origin, files)]


def comparer(gh):
    """compare(a, b) for unreviewed_ranges()."""
    from shared.github.api import GitHubError

    def compare(a, b):
        try:
            got = gh.get(f'compare/{a}...{b}')
        except GitHubError as exc:
            if exc.status not in (404, 422):
                raise
            return [f'(GitHub cannot compare {a[:12]} with {b[:12]})'], a
        rows = got.get('files') or []
        files = [name for f in rows for name in (f.get('previous_filename'), f['filename']) if name]
        if len(rows) >= 300:   # GitHub lists no more than this
            files.append('(300 files or more)')
        return files, (got.get('merge_base_commit') or {}).get('sha') or a
    return compare


def board_differences(cfg, story):
    """What keeps the Story and its direct subtasks, as Paca shows them now, from being what the record says.
    Whether a person's subtask for after the merge is done is not looked at. Nothing is written, to neither."""
    if not board_on(cfg):
        return []
    try:
        linked, shown = read_subtasks_and_status(cfg, story)
    except StoryLost as lost:
        return [f"board:{lost.how.upper()}:{story['story']}"]
    except PacaError as exc:
        print(f'hint: {exc}', file=sys.stderr)
        return [f'board:NOT_READ:{exc.status}']
    found, (behind, _) = compare_links(cfg, story, linked), compare_story(cfg, story, shown)
    later = [t['key'] for t in story['tasks'] if t.get('after_merge')]
    return [f"board:{line.split(' ', 2)[0]}:{line.split(' ', 2)[1]}"
            for line in found['problems'] + ([behind] if behind else [])] \
        + [f"board:NEW:{item['key']}" for item in found['new']] + [f'board:LATE:{key}' for key in found['late']] \
        + [f'board:CHANGED:{key}' for key, change in found['changed'].items()
           if key not in later or 'owner' in change]
