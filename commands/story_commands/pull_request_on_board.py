"""Shows a Story's pull request on the Paca board. It is linked to the Story and to each subtask of the team, once while
it is open and once more after the merge: Paca asks GitHub for its state only when it is linked. Without a linked
repository the Story gets one comment with the address instead. A failure here stops nothing. Library only.

`pr_on_board` in the record has the keys that are linked, for the open and for the merged pull request, and the id of
the comment.
"""
from shared.paca.api import Paca, PacaError
from shared.paca.git_integration import link_pull_request, linked_repository_id
from shared.settings import board_on
from shared.story.compare_subtasks import classify
from shared.story.read_board import StoryLost, read_story, read_subtasks
from shared.story.record_questions import is_human
from shared.story.records import write_record
from shared.story.status import CLOSED, TaskOwner
from shared.story.story_on_board import stopped_on_board
from shared.team.roles import TeamRole


def may_ask_paca(cfg, data):
    """Not while auto-merge is on, for whatever head: the merge gate waits for the lock on the records only so long."""
    waits_for_merge = data.get('armed') and not data.get('merged')
    return (board_on(cfg) and data.get('pr') and data['state'] not in CLOSED and not stopped_on_board(data)
            and not waits_for_merge)


def is_refusal(exc):
    return 400 <= exc.status < 500


def repository_id_or_none(cfg, paca):
    """None also when Paca refuses the question, because the role of the key lacks git:read."""
    try:
        return linked_repository_id(paca, cfg['repo'])
    except PacaError as exc:
        if exc.status == 403:
            return None
        raise


def link_to_each(cfg, data, paca, repository_id, linked, keys):
    """Links the pull request to those of these tasks that are the Story and the team's subtasks on the board now.
    Returns the words for each link that failed. The first call without an answer ends it."""
    subtasks = read_subtasks(paca, read_story(cfg, data, paca))
    ids = {data['story']: data['story_id'],
           **{item['key']: item['id'] for item in subtasks if classify(cfg, item)[0] == TaskOwner.AI}}
    keys, failed = [key for key in keys if key in ids], []
    for position, key in enumerate(keys):
        try:
            link_pull_request(paca, ids[key], repository_id, data['pr'])
        except PacaError as exc:
            if not is_refusal(exc):
                return [*failed, f"{', '.join(keys[position:])}: {exc}"]
            failed.append(f'{key}: {exc}')
            continue
        linked.append(key)
        write_record(cfg, data)
    return failed


def find_or_add_comment(cfg, data, paca):
    """The id of the comment with the address, or None: after the merge none is added. One whose answer was lost is
    found by its text."""
    read_story(cfg, data, paca)
    text = f"Pull request: https://github.com/{cfg['repo']}/pull/{data['pr']}"
    conductor = cfg['paca']['members'][TeamRole.CONDUCTOR]
    for comment in paca.comments(data['story_id']):
        if (comment['author'], comment['content']) == (conductor, {'text': text}):
            return comment['id']
    return None if data.get('merged') else paca.add_comment(data['story_id'], text)


def link_or_comment(cfg, data, last_try):
    """Makes what is due and writes the record after each success. Returns the words for what is missing then, or ''."""
    shown = data.setdefault('pr_on_board', {'linked_while_open': [], 'linked_after_merge': [], 'comment': None})
    linked = shown['linked_after_merge' if data.get('merged') else 'linked_while_open']
    keys = [data['story']] + [t['key'] for t in data['tasks'] if not is_human(t) and not t.get('detached')]
    keys = [key for key in keys if key not in linked]
    if not keys:
        return ''
    missing = f"no link to {', '.join(keys)}"
    try:
        paca = Paca(cfg)
        if repository_id := repository_id_or_none(cfg, paca):
            failed = link_to_each(cfg, data, paca, repository_id, linked, keys)
            return f"no link to {'; '.join(failed)}" if failed else ''
        if shown['comment'] or data.get('merged') and not last_try:
            return ''
        missing = f"no comment with its address on {data['story']}"
        shown['comment'] = find_or_add_comment(cfg, data, paca)
        if not shown['comment']:
            return missing
        write_record(cfg, data)
        return ''
    except (PacaError, StoryLost) as exc:
        return f'{missing}: {exc}'


def show_pull_request(cfg, data, last_try=False):
    """After every command that changes the record, and as the `last_try` before a merged Story is closed. Prints one
    line for what is missing, and changes nothing else for the command."""
    if not may_ask_paca(cfg, data):
        return
    if missing := link_or_comment(cfg, data, last_try):
        print(f"NOT_SHOWN pull request #{data['pr']} on the board: {missing} "
              + ('(the Story is closed without it)' if last_try else '(a later command tries again)'))
