"""The Story's subtasks on the board against its record: what the record takes over, and what is a problem. Without any
I/O. Library only.
"""
from shared.paca.api import MemberType
from shared.paca.statuses import BoardStatus
from shared.story.record_questions import armed_on_head
from shared.story.status import TaskOwner, TaskStatus


def relevant(cfg, subtasks):
    """Only a Task or a Bug is a work item."""
    return [item for item in subtasks if item['type'] in (cfg['paca']['types'][k] for k in ('task', 'bug'))]


def classify(cfg, item):
    """(owner, problem) from the assignees, {member id: kind}. A human member makes it that person's, and
    so does one who left the project (no kind: nothing says any more what they were). Otherwise it is
    the team's, also when nobody is assigned. A role is a member of the settings who is still there."""
    person = any(kind in (MemberType.HUMAN, None) for kind in item['assignees'].values())
    role = any(kind and member in cfg['paca']['members'].values() for member, kind in item['assignees'].items())
    owner = TaskOwner.HUMAN if person else TaskOwner.AI
    return owner, 'is assigned to a person and to a role at once' if person and role else None


def on_board(item):
    """What the kit writes to a task, as the board has it."""
    return {'status': item['status'], 'assignees': sorted(item['assignees'])}


def compare_links(cfg, data, linked):
    """The Story's direct subtasks (`linked`) against the record. Pure; changes nothing. After the merge
    nothing is built again, so the record then follows the board only in whether a person's task is
    done; any other difference is a problem, and `next` waits for a clean sync.

    new       items to add to the record (a person, or a lost reply, put them on the board)
    late      items added after auto-merge was armed: follow-up work, not part of this Story
    changed   {key: {field: value}} the record should take over from the board
    seen      {key: on_board()} of the team's tasks that it has not written to yet
    taken     {key: on_board()} of the team's tasks that a person took after they were started: a problem too
    problems  lines that stop the loop until someone settles them
    """
    done_name = cfg['paca']['statuses'][BoardStatus.DONE]
    recorded = {t['key']: t for t in data.get('tasks', [])}
    out = {'new': [], 'late': [], 'changed': {}, 'seen': {}, 'taken': {}, 'problems': []}
    seen = set()
    for item in relevant(cfg, linked):
        key = item['key']
        if key not in seen:
            seen.add(key)
            compare_subtask(cfg, data, item, recorded.get(key), done_name, out)
    out['problems'] += no_subtasks_any_more(data, recorded, seen)
    return out


# The steps of compare_links(). `task` is the record of the subtask `item`, or None; `out` is its result.

def compare_subtask(cfg, data, item, task, done_name, out):
    key = item['key']
    owner, conflict = classify(cfg, item)
    board_done = item['status'] == done_name
    if not task and (armed_on_head(data) or data.get('merged')):
        out['late'].append(key)
        return
    problem = problem_on_board(item, task, owner, conflict, board_done)
    if problem:
        out['problems'].append(problem)
        return
    if owner == TaskOwner.AI and (not task or task['status'] == TaskStatus.TODO or not task.get('board')):
        out['seen'][key] = on_board(item)
    if not task:
        out['new'].append({'key': key, 'type': item['type'], 'summary': item['title'], 'owner': owner,
                           'status': TaskStatus.DONE if board_done else TaskStatus.TODO})
        return
    if task.get('owner', TaskOwner.AI) != owner:
        if task['status'] != TaskStatus.TODO or data.get('merged'):
            refuse_new_owner(item, task, owner, out)
            return
        # The mark goes too: with it, a task of the team would never be built.
        out['changed'][key] = {'owner': owner, 'after_merge': False}
    compare_task_status(item, task, owner, board_done, out)


def problem_on_board(item, task, owner, conflict, board_done):
    """The problem that ends the look at a subtask, or None."""
    key = item['key']
    if conflict:
        return f'ASSIGNEE_CONFLICT {key} {conflict}'
    if owner == TaskOwner.HUMAN:
        return None
    if not item['status']:
        return f'NO_STATUS {key} has no status on the board'
    if board_done and (not task or task['status'] != TaskStatus.DONE):
        return f'DONE_WITHOUT_REVIEW {key} is Done on the board without its reviews'
    return None


def refuse_new_owner(item, task, owner, out):
    """A task that was started, or any after the merge, keeps the owner it has in the record."""
    key = item['key']
    out['problems'].append(f'OWNER_CHANGED {key} is already {task["status"]} as '
                           f"{task.get('owner', TaskOwner.AI)}")
    if owner == TaskOwner.HUMAN:
        out['taken'][key] = on_board(item)


def compare_task_status(item, task, owner, board_done, out):
    """The record follows the board for a person's task; for one of the team a difference is a problem."""
    key = item['key']
    if owner == TaskOwner.HUMAN:
        task_status = TaskStatus.DONE if board_done else TaskStatus.TODO
        if task['status'] != task_status:
            out['changed'].setdefault(key, {})['status'] = task_status
        return
    if task['status'] == TaskStatus.DONE and not board_done:
        out['problems'].append(f"NOT_DONE_ON_BOARD {key} passed its reviews but the board says {item['status']}")


def no_subtasks_any_more(data, recorded, seen):
    """A problem line for each recorded task that is not on the board under the Story and was not detached."""
    return [f"NOT_A_SUBTASK {key} is no longer a subtask of {data['story']}"
            for key, task in recorded.items() if key not in seen and not task.get('detached')]
