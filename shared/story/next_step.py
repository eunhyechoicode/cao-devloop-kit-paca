"""The one thing to do next in a Story, from its record and the settings, without any I/O. Library only."""
from enum import StrEnum

from shared.settings import board_on
from shared.story.record_questions import (armed_on_head, is_human, last_result, open_before_merge, open_human,
                                           work_snapshot)
from shared.story.status import CLOSED, PullRequestStage, StoryEnd, Verdict
from shared.story.task_status import STATUS_JOB, acting, status_of, verdicts

REPORT_STEPS = ('field', 'comment')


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
