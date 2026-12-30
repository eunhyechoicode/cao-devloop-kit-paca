"""Shows a Story's pull request on the Paca board. It is linked to the Story and to each subtask of the team, once while
it is open and once more after the merge: Paca asks GitHub for its state only when it is linked. Without a linked
repository the Story gets one comment with the address instead. A failure here stops nothing. Library only.

`pr_on_board` in the record has the keys that are linked, for the open and for the merged pull request, whether the
comment was due while it was open, and the id of the comment once Paca confirmed it.
"""
from shared.paca.api import Paca, PacaError
from shared.paca.git_integration import link_pull_request, linked_repository_id
from shared.settings import board_on
from shared.story.compare_subtasks import classify, relevant
from shared.story.read_board import StoryLost, read_story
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


def ends_the_round(exc):
    """A Story that a person stopped or took, or a call without an answer. A refusal is about one task only."""
    return isinstance(exc, StoryLost) or not 400 <= exc.status < 500


def repository_id_or_none(cfg, paca):
    """None also when Paca refuses the question, because the role of the key lacks git:read."""
    try:
        return linked_repository_id(paca, cfg['repo'])
    except PacaError as exc:
        if exc.status == 403:
            return None
        raise


def id_to_link(cfg, data, paca, key, kinds):
    """The id of the Story, or of a subtask that is a work item of the team on the board now; None for any other key.
    Read before each link, because the one before it waited for GitHub. `kinds` are those of the members."""
    story = read_story(cfg, data, paca)
    if key == data['story']:
        return story['id']
    for item in relevant(cfg, paca.subtasks(story['id'])):
        if item['key'] == key:
            owner, _ = classify(cfg, dict(item, assignees={a: kinds.get(a) for a in item['assignees']}))
            return item['id'] if owner == TaskOwner.AI else None
    return None


def link_to_each(cfg, data, paca, repository_id, linked, keys):
    """Links the pull request to each of these tasks that is to get a link now. Returns the words for each link that
    failed."""
    failed, kinds = [], {}
    for position, key in enumerate(keys):
        try:
            if key != data['story'] and not kinds:
                kinds = {m['id']: m['kind'] for m in paca.members()}
            task_id = id_to_link(cfg, data, paca, key, kinds)
            if not task_id:
                continue
            link_pull_request(paca, task_id, repository_id, data['pr'])
        except (PacaError, StoryLost) as exc:
            if ends_the_round(exc):
                return [*failed, f"no link to {', '.join(keys[position:])}: {exc}"]
            failed.append(f'no link to {key}: {exc}')
            continue
        linked.append(key)
        write_record(cfg, data)
    return failed


def find_or_add_comment(cfg, data, paca):
    """The id of the comment with the address, or None: after the merge none is added. One whose answer was lost is
    found by its text."""
    text = f"Pull request: https://github.com/{cfg['repo']}/pull/{data['pr']}"
    own = cfg['paca']['members'][TeamRole.CONDUCTOR], {'text': text}
    for comment in paca.comments(data['story_id']):
        if (comment['author'], comment['content']) == own:
            return comment['id']
    if data.get('merged'):
        return None
    read_story(cfg, data, paca)     # after its comments: a person may have stopped or taken it while they were read
    return paca.add_comment(data['story_id'], text)


def make_comment(cfg, data, paca, no_comment):
    """Returns the words for the comment when it is missing then."""
    try:
        data['pr_on_board']['comment'] = find_or_add_comment(cfg, data, paca)
    except (PacaError, StoryLost) as exc:
        return [f'{no_comment}: {exc}']
    write_record(cfg, data)
    return [] if data['pr_on_board']['comment'] else [no_comment]


def link_or_comment(cfg, data, last_try):
    """Makes what is due and writes the record after each success. Returns the words for what is missing then. After the
    merge only the last try names the comment: when it was due while the pull request was open and is not confirmed."""
    shown = data.setdefault('pr_on_board', {'linked_while_open': [], 'linked_after_merge': [],
                                            'comment_due': False, 'comment': None})
    linked = shown['linked_after_merge' if data.get('merged') else 'linked_while_open']
    keys = [data['story']] + [t['key'] for t in data['tasks'] if not is_human(t) and not t.get('detached')]
    keys = [key for key in keys if key not in linked]
    no_links, no_comment = f"no link to {', '.join(keys)}", f"no comment with its address on {data['story']}"
    unconfirmed = [no_comment] if last_try and shown['comment_due'] and not shown['comment'] else []
    if not keys:
        return unconfirmed
    try:
        paca = Paca(cfg)
        repository_id = repository_id_or_none(cfg, paca)
    except PacaError as exc:
        return [*unconfirmed, f'{no_links}: {exc}']
    if not data.get('merged'):
        shown['comment_due'] = not repository_id
        write_record(cfg, data)
    if repository_id:
        return unconfirmed + link_to_each(cfg, data, paca, repository_id, linked, keys)
    if data.get('merged') and not last_try:
        return []
    if not shown['comment_due']:
        return [f'{no_links}: the repository is not linked in Paca, or the role of the key lacks git:read']
    return [] if shown['comment'] else make_comment(cfg, data, paca, no_comment)


def show_pull_request(cfg, data, last_try=False):
    """After every command that changes the record, and as the `last_try` before a merged Story is closed. Prints one
    line for what is missing, and changes nothing else for the command."""
    if not may_ask_paca(cfg, data):
        return
    if missing := link_or_comment(cfg, data, last_try):
        print(f"NOT_SHOWN pull request #{data['pr']} on the board: {'; '.join(missing)} "
              + ('(the Story is closed without it)' if last_try else '(a later command tries again)'))
