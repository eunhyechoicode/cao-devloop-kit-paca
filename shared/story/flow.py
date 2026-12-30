#!/usr/bin/env python3
"""The rules of one Story's run, without any I/O: which status of the board goes with which internal
step, what comes next, how the Story's subtasks on the board compare with the record, and the
text of the final report. commands/story.py, commands/merge_gate.py and the tests use it. Library only.

Internal steps and the statuses of the board are kept apart on purpose. A task is `implementing`,
`review`, `filter`, `fixing` or `done` here; the board only ever shows Todo, In Progress, Review and
Done. A Story is taken from Backlog or Todo; nothing here moves one out of Refinement. A stop has no
status of its own: it is `blocked` in the record, and the Story keeps the status it had. Only a person stops one
by its status: they set it to Refinement (the reason REFINEMENT), and set the old status back to let it go on.

A task runs in one lane, normal or hard, which the conductor chooses before the work starts. Each
lane has its own developer, reviewer and filter. On one commit the reviewer reviews, then the filter
keeps each blocker it can confirm and drops the others with a reason; only the filter's verdict
decides between a fix and done.
The Story's own record keeps `state` (tasks, pr, merged, abandoned), which devloop-pr-watch relies on,
and next to it `board_status`, `blocked`, how it `ended` without a merge, and the head commits each
result belongs to.
"""
from datetime import datetime
from enum import StrEnum

from shared.paca.api import MemberType
from shared.paca.statuses import BoardStatus
from shared.settings import board_on
from shared.story.status import (CLOSED, PullRequestStage, ReviewStage, StopReason, StoryEnd, TaskOwner, TaskStatus,
                                 Verdict)
from shared.team.roles import Job, Lane, TeamRole, lane_role

TASK_TO_BOARD = {TaskStatus.TODO: BoardStatus.TODO, TaskStatus.IMPLEMENTING: BoardStatus.IN_PROGRESS,
                 TaskStatus.FIXING: BoardStatus.IN_PROGRESS, TaskStatus.REVIEW: BoardStatus.REVIEW,
                 TaskStatus.FILTER: BoardStatus.REVIEW, TaskStatus.DONE: BoardStatus.DONE}
# The job that has the task at each status; the lane says which of the two agents does it.
STATUS_JOB = {TaskStatus.TODO: Job.DEVELOPER, TaskStatus.IMPLEMENTING: Job.DEVELOPER,
              TaskStatus.FIXING: Job.DEVELOPER, TaskStatus.REVIEW: Job.REVIEWER, TaskStatus.FILTER: Job.FILTER}
REPORT_STEPS = ('field', 'comment')
STARTS = (BoardStatus.BACKLOG, BoardStatus.TODO)      # where a Story may start

# How a Story moves: from its status on the board, compare_story tells whether it is only behind.
STORY_MOVES = {BoardStatus.BACKLOG: (BoardStatus.IN_PROGRESS,), BoardStatus.TODO: (BoardStatus.IN_PROGRESS,),
               BoardStatus.IN_PROGRESS: (BoardStatus.REVIEW,),
               BoardStatus.REVIEW: (BoardStatus.IN_PROGRESS, BoardStatus.DONE)}


def find_shortest_path(moves, start, end):
    """The statuses to pass through from start to end, end included; None when there is no way."""
    paths, seen = [[start]], {start}
    while paths:
        path = paths.pop(0)
        if path[-1] == end:
            return path[1:]
        for step in moves.get(path[-1], ()):
            if step not in seen:
                seen.add(step)
                paths.append(path + [step])
    return None


def status_key(cfg, name):
    """The kit's word for the name of a status, or None for a name it does not know."""
    return next((k for k, v in cfg['paca']['statuses'].items() if v == name), None)


def status_name(cfg, key):
    """The name on the board of a status in the kit's word."""
    return cfg['paca']['statuses'][key]


def unfinished(cfg, blockers):
    """The blockers that are not Done. One that the key may not read has no status, so it is one of them."""
    return [b for b in blockers if b['status'] != cfg['paca']['statuses'][BoardStatus.DONE]]


def not_admitted(cfg, story, members, blockers):
    """Why a Story, as Paca has it, may not start, or None."""
    conf = cfg['paca']
    names = {m['id']: m['name'] for m in members}
    team = [m['id'] for m in members if m['kind'] != MemberType.HUMAN]
    # Someone who left the project is still an assignee, and nothing says any more what they were.
    people = [names.get(a, f'{a} (no member any more)') for a in story['assignees'] if a not in team]
    start, done = [conf['statuses'][k] for k in STARTS], conf['statuses'][BoardStatus.DONE]
    waits_for = [b['key'] or f"{b['id']} (the key may not read it)" for b in unfinished(cfg, blockers)]
    if story['type'] != conf['types']['story']:
        return f"type={story['type'] or 'none'}, only a {conf['types']['story']} starts a run"
    if story['status'] not in start:
        return f"status={story['status'] or 'none'}, not {' or '.join(start)}"
    if people:
        return f"it is assigned to a person: {', '.join(people)}"
    if conf['members'][TeamRole.CONDUCTOR] not in story['assignees']:
        return 'it is not assigned to the conductor'
    if waits_for:
        return f"it is blocked by {', '.join(waits_for)}, not {done} yet"
    return None


def stopped_on_board(data):
    """Does the record know that a person stopped the Story with the status Refinement? Any other stop that is open
    then is kept in this one, as `under`."""
    return (data.get('blocked') or {}).get('reason') == StopReason.REFINEMENT


def is_human(task):
    return task.get('owner') == TaskOwner.HUMAN


def open_before_merge(data):
    return [t for t in data.get('tasks', []) if not t.get('after_merge') and t.get('status') != TaskStatus.DONE]


def open_human(data):
    return [t for t in data.get('tasks', []) if is_human(t) and t.get('status') != TaskStatus.DONE]


def task_under_way(data):
    """The task that is being worked on, or None. Only an AI task is ever between todo and done."""
    return next((t for t in data['tasks'] if t['status'] not in (TaskStatus.TODO, TaskStatus.DONE)), None)


def work_snapshot(data):
    """What the task records on the pull request have to cover: every task and its last commit."""
    return {t['key']: t.get('head') or '' for t in data.get('tasks', [])}


def taken_by_person(data):
    """{key: on_board()} of the subtasks that a sync found taken by a person, for the stop that is open. What was seen
    first stays until the stop ends, because a person's word is about that. {} without a stop."""
    return (data.get('links') or {}).get('taken', {}) if data.get('blocked') else {}


def last_result(data, stage, head):
    """The newest verify or final verdict on this head, or None."""
    for res in reversed(data.get('pr_results', [])):
        if res.get('stage') == stage and res.get('head') == head:
            return res.get('verdict')
    return None


def set_board_status(data):
    """The status the work has reached, worked out from the record after every command. The Story is in
    Review when no task is under way and the last thing that counts is a verify, or a result that is
    no FAIL; what counts besides is an AI task that was done, because it brings new commits. Otherwise
    it is In Progress. A stopped Story keeps the status it has and remembers where it goes on. After
    the merge only `reported` moves it, and a closed one stays where it is."""
    if data.get('merged') or data['state'] in CLOSED:
        return
    last = next((e for e in reversed(data['history']) if e['event'] in ('verify', 'pr-result')
                 or e['event'] == 'task' and e['status'] == TaskStatus.DONE and e['owner'] == TaskOwner.AI),
                {'event': 'open'})
    checked = last['event'] in ('verify', 'pr-result') and last.get('verdict') != Verdict.FAIL
    board_status = BoardStatus.REVIEW if checked and not task_under_way(data) else BoardStatus.IN_PROGRESS
    if data.get('blocked'):
        data['blocked']['resume'] = board_status
    else:
        data['board_status'] = board_status


def armed_on_head(data):
    return bool(data.get('armed')) and data['armed'].get('head') == data.get('pr_head')


class UnknownStatus(ValueError):
    """The record gives a task a status that is none; the message names it and the allowed ones."""


def status_of(task):
    """The task's status as the record has it, for a look into TASK_TO_BOARD or STATUS_JOB."""
    if task['status'] not in TaskStatus:
        raise UnknownStatus(f"{task['key']} has the status {task['status']!r}; allowed: {', '.join(TaskStatus)}")
    return task['status']


def acting(cfg, task, job):
    """The role that does `job` (developer, reviewer or filter) for the task now. A normal-lane task that needed
    limits.hard_lane_after_fixes fixes has its later reviews and filters done by the hard lane. The fixes stay with the
    developer who wrote the task."""
    lane = task.get('lane') or Lane.NORMAL
    if job != Job.DEVELOPER and task.get('rounds', 0) >= cfg['limits']['hard_lane_after_fixes']:
        lane = Lane.HARD
    return lane_role(job, lane)


def verdicts(task):
    """`review=FAIL filter=PASS `: what was said about the task's present commit."""
    seen = task.get('reviews') or {}
    return ''.join(f"{stage}={seen[stage]['verdict']} " for stage in ReviewStage
                   if seen.get(stage) and seen[stage].get('head') == task.get('head'))


class NextStep(StrEnum):
    """The one thing to do next in a Story, the first word that `devloop story next` prints. The table at the head of
    agents/playbooks/conductor.md says what the conductor does at each."""
    BLOCKED = 'BLOCKED'
    CLOSED = 'CLOSED'
    SYNC_FIRST = 'SYNC_FIRST'
    AFTER_MERGE = 'AFTER_MERGE'
    REPORT = 'REPORT'
    CLOSE = 'CLOSE'
    PLAN = 'PLAN'
    WAIT_HUMAN = 'WAIT_HUMAN'
    NEXT = 'NEXT'                       # a task of the team
    ALL_DONE = 'ALL_DONE'               # all before the merge, and there is no pull request yet
    REFRESH_DOCS = 'REFRESH_DOCS'
    VERIFY_SENT = 'VERIFY_SENT'
    FIX_NEEDED = 'FIX_NEEDED'
    VERIFY = 'VERIFY'
    FINAL_REVIEW = 'FINAL_REVIEW'
    ARMED = 'ARMED'
    GATE = 'GATE'
    DISARM = 'DISARM'                   # auto-merge is on and something else comes first: turn it off before that


def next_step(cfg, data):
    """(word, detail): the one thing to do next, from the first question that holds. It depends only on the record and
    the settings, so a conductor that starts again in the middle of a Story goes on from the right place."""
    word, detail = (story_is_stopped(data)
                    or story_is_closed(data)
                    or story_is_merged(cfg, data)
                    or sync_is_due(cfg, data)
                    or tasks_are_not_planned(data)
                    or task_is_open(cfg, data)
                    or pull_request_is_missing(data)
                    or task_records_are_outdated(cfg, data)
                    or verify_has_not_passed(data)
                    or final_review_has_not_passed(data)
                    or auto_merge_is_on_for_this_head(data)
                    or merge_gate_is_next(data))
    if data.get('armed') and not data.get('merged') and word not in (NextStep.ARMED, NextStep.SYNC_FIRST):
        return NextStep.DISARM, (f"run KIT/bin/devloop merge_gate --story {data['story']} --disarm, then: "
                                 f'{word} {detail}').rstrip()
    return word, detail


def closed_as(data):
    """`merged` or `abandoned`; when the Story was taken from the team, also how, and what was found."""
    end = data.get('ended') or {'how': StoryEnd.GIVEN_UP}
    return data['state'] + ('' if end['how'] == StoryEnd.GIVEN_UP else f" {end['how']}: {end['found']}")


# The questions of next_step(), in its order. Each gives (word, detail) when it holds, otherwise None.

def story_is_stopped(data):
    blocked = data.get('blocked')
    if not blocked:
        return None
    question = blocked.get('question') or {}
    failed = question.get('failed')
    if question and not question['person']:      # the team gives the Story up
        if failed != blocked['note']:
            return NextStep.CLOSE, '--result abandoned' + (f' not_done={failed}' if failed else '')
        failed = None                            # refused: the note says it, and a person has to act
    return NextStep.BLOCKED, (f"reason={blocked['reason']} resume={blocked['resume']} "
                              f"step={blocked.get('step') or '-'} note={blocked.get('note') or '-'}"
                              + (f" not_asked={failed}" if failed else ''))


def story_is_closed(data):
    return (NextStep.CLOSED, closed_as(data)) if data.get('state') in CLOSED else None


def story_is_merged(cfg, data):
    if not data.get('merged'):
        return None
    board = board_on(cfg)
    if board and (data.get('links') or {}).get('ok') is False:
        return NextStep.SYNC_FIRST, 'settle what the last sync found, then run devloop story sync'
    persons_tasks = open_human(data)
    if persons_tasks:
        return NextStep.AFTER_MERGE, ','.join(task['key'] for task in persons_tasks)
    if not board:
        return NextStep.CLOSE, f"--result merged pr={data.get('pr')}"
    result = data.get('result')
    if not result:
        return NextStep.REPORT, 'result'
    for step in REPORT_STEPS:
        if step not in (result.get('reported') or {}):
            return NextStep.REPORT, f"{step} file={result['file']}"
    return NextStep.REPORT, 'done'


def sync_is_due(cfg, data):
    if board_on(cfg) and data.get('sync_due', True):
        return NextStep.SYNC_FIRST, 'run devloop story sync'
    return None


def tasks_are_not_planned(data):
    if data.get('planned', bool(data.get('tasks'))):
        return None
    recorded = ','.join(task['key'] for task in data.get('tasks', []))
    return NextStep.PLAN, ('split the Story into tasks, then run devloop story planned; '
                           f"recorded so far: {recorded or 'none'}")


def task_is_open(cfg, data):
    open_tasks = open_before_merge(data)
    if not open_tasks:
        return None
    task = open_tasks[0]
    if is_human(task):
        return NextStep.WAIT_HUMAN, f"{task['key']} summary={task['summary']}"
    return NextStep.NEXT, (f"{task['key']} status={task['status']} rounds={task['rounds']} "
                           f"lane={task.get('lane') or '-'} to={acting(cfg, task, STATUS_JOB[status_of(task)])} "
                           f"{verdicts(task)}summary={task['summary']}")


def pull_request_is_missing(data):
    return None if data.get('pr') else (NextStep.ALL_DONE, '')


def task_records_are_outdated(cfg, data):
    if (cfg.get('doc_tasks') or {}).get('enabled') and data.get('docs_for') != work_snapshot(data):
        return NextStep.REFRESH_DOCS, f"pr={data['pr']}"
    return None


def verify_has_not_passed(data):
    """On the present head. One that was sent for it and has no answer yet counts, also after an earlier PASS."""
    pr_number, head = data['pr'], data.get('pr_head')
    verify_verdict = last_result(data, PullRequestStage.VERIFY, head)
    if data.get('verify_sent') == head and head:
        return NextStep.VERIFY_SENT, f'pr={pr_number} head={head}'
    if verify_verdict == Verdict.FAIL:
        return NextStep.FIX_NEEDED, f'from=verify pr={pr_number} head={head}'
    if verify_verdict != Verdict.PASS:
        return NextStep.VERIFY, f"pr={pr_number} head={head or 'the pull request head'}"
    return None


def final_review_has_not_passed(data):
    pr_number, head = data['pr'], data.get('pr_head')
    final_verdict = last_result(data, PullRequestStage.FINAL, head)
    if final_verdict == Verdict.FAIL:
        return NextStep.FIX_NEEDED, f'from=final pr={pr_number} head={head}'
    if final_verdict != Verdict.PASS:
        return NextStep.FINAL_REVIEW, f'pr={pr_number} head={head}'
    return None


def auto_merge_is_on_for_this_head(data):
    if armed_on_head(data):
        return NextStep.ARMED, (f"pr={data['pr']} head={data.get('pr_head')} run devloop story merged; "
                                'NOT_MERGED means wait for devloop-pr-watch')
    return None


def merge_gate_is_next(data):
    """The last one: it always holds."""
    head, turned_off = data.get('pr_head'), data.get('turned_off') or {}
    why = f" turned_off={turned_off['why']}" if turned_off.get('head') == head else ''
    return NextStep.GATE, f"pr={data['pr']} head={head}{why}"


# ---------------------------------------------------------------- the Story's subtasks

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


def compare_story(cfg, data, shown):
    """The Story's status on the board against the record: (problem line or None, statuses to go through)."""
    due, seen, names = data.get('board_status'), status_key(cfg, shown), cfg['paca']['statuses']
    if not due or seen == due or seen == BoardStatus.REFINEMENT and stopped_on_board(data):
        return None, []
    says = f"{data['story']} is {shown or 'without a status'} on the board, the record says {names[due]}"
    path = find_shortest_path(STORY_MOVES, seen, due)
    return (f'STATUS_BEHIND {says}', path) if path else (f'STATUS_CONFLICT {says}', [])


# ---------------------------------------------------------------- where the time went

STEPS = (TaskStatus.IMPLEMENTING, TaskStatus.REVIEW, TaskStatus.FILTER, TaskStatus.FIXING)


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


# ---------------------------------------------------------------- the final report

def verify_rows(report):
    """`| step | command | result |` rows of a verify report, as "step: result"."""
    rows = []
    for line in report.splitlines():
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) == 3 and line.strip().startswith('|') and cells[0].lower() != 'step' \
                and not set(cells[0]) <= set('-: '):
            rows.append(f'{cells[0]}: {cells[2]}')
    return rows


def result_text(cfg, data, tests):
    """Result Summary: what the person who handed over the Story gets back on the board."""
    merged = data['merged']
    verified = next((pr_result['head'] for pr_result in reversed(data.get('pr_results', []))
                     if pr_result['stage'] == PullRequestStage.VERIFY and pr_result['verdict'] == Verdict.PASS), None)
    lines = [data['summary'], '',
             f"Pull request: https://github.com/{cfg['repo']}/pull/{data['pr']} (merged)",
             f"Verified commit: {verified or 'none recorded'}"]
    if verified != merged.get('head'):
        lines.append(f"Merged commit: {merged.get('head')} (not the verified one)")
    lines.append(f'Tests: {tests}')
    lines.append('Work items: ' + ', '.join(
        f"{t['key']} {t['summary']}" + (' (by a person)' if is_human(t) else '') for t in data['tasks']))
    lines.append('Left to check: ' + (', '.join(t['key'] for t in open_human(data)) or 'nothing'))
    return '\n'.join(lines) + '\n'
