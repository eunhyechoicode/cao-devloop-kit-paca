#!/usr/bin/env python3
"""The rules of one Story's run, without any I/O: which Jira status goes with which internal
step, what comes next, how the Story's linked Jira work items compare with the record, and the
text of the final report. story.py, merge_gate.py and the tests use it. Library only.

Internal steps and Jira statuses are kept apart on purpose. A task is `implementing`, `review`,
`filter`, `fixing` or `done` here; Jira only ever shows To Do, In Progress, Review and Done.

A task runs in one lane, normal or hard, which the conductor chooses before the work starts. Each
lane has its own developer, reviewer and filter. On one commit the reviewer reviews, then the filter
keeps each blocker it can confirm and drops the others with a reason; only the filter's verdict
decides between a fix and done.
The Story's own record keeps `state` (tasks, pr, merged, abandoned), which pr-watch relies on,
and next to it `jira_status`, `blocked` and the head commits each result belongs to.
"""
from datetime import datetime

from workplace import JOBS, LANES, jira_on, lane_role  # noqa: F401 (LANES: for story.py)

TASK_STATUSES = ('todo', 'implementing', 'review', 'filter', 'fixing', 'done')
REVIEW_STAGES = ('review', 'filter')
TASK_TO_JIRA = {'todo': 'todo', 'implementing': 'in_progress', 'fixing': 'in_progress',
                'review': 'review', 'filter': 'review', 'done': 'done'}
# The job that has the task at each status; the lane says which of the two agents does it.
STATUS_JOB = {'todo': 'developer', 'implementing': 'developer', 'fixing': 'developer',
              'review': 'reviewer', 'filter': 'filter'}
# A normal-lane task that needed this many fixes has its later reviews and filters done by the hard
# lane. The fixes stay with the developer who wrote the task.
HARDER_AFTER_FIXES = 2
RESUMABLE = ('in_progress', 'testing', 'review')
REASONS = ('HUMAN_DECISION', 'HUMAN_APPROVAL', 'DEPENDENCY', 'INFRASTRUCTURE', 'AGENT_FAILURE',
           'RETRY_LIMIT', 'AFTER_MERGE')
REPORT_STEPS = ('field', 'comment')
CLOSED = ('merged', 'abandoned')

# The transitions the Jira workflow has to offer (docs/jira.md). Where no direct one exists, the
# kit goes through the statuses between, for example Review, In Progress, Testing.
STORY_MOVES = {'ready': ('in_progress',), 'in_progress': ('testing', 'blocked'),
               'testing': ('review', 'in_progress', 'blocked'), 'review': ('in_progress', 'done', 'blocked'),
               'blocked': ('in_progress', 'testing', 'review', 'done')}
TASK_MOVES = {'todo': ('in_progress',), 'in_progress': ('review',), 'review': ('in_progress', 'done')}


def hops(moves, start, end):
    """The statuses to pass through from start to end, end included; None when there is no way.
    Blocked is never only passed through."""
    paths, seen = [[start]], {start}
    while paths:
        path = paths.pop(0)
        if path[-1] == end:
            return path[1:]
        for step in moves.get(path[-1], ()):
            if step not in seen and (step != 'blocked' or step == end):
                seen.add(step)
                paths.append(path + [step])
    return None


def status_key(cfg, name):
    """The kit's word for a Jira status name, or None for a name it does not know."""
    return next((k for k, v in cfg['jira']['statuses'].items() if v.lower() == str(name).lower()), None)


def is_human(task):
    return task.get('owner') == 'human'


def open_before_merge(data):
    return [t for t in data.get('tasks', []) if not t.get('after_merge') and t.get('status') != 'done']


def open_human(data):
    return [t for t in data.get('tasks', []) if is_human(t) and t.get('status') != 'done']


def work_snapshot(data):
    """What the task records on the pull request have to cover: every task and its last commit."""
    return {t['key']: t.get('head') or '' for t in data.get('tasks', [])}


def last_result(data, stage, head):
    """The newest verify or final verdict on this head, or None."""
    for res in reversed(data.get('pr_results', [])):
        if res.get('stage') == stage and res.get('head') == head:
            return res.get('verdict')
    return None


def armed_on_head(data):
    return bool(data.get('armed')) and data['armed'].get('head') == data.get('pr_head')


def acting(task, job):
    """The role that does `job` (developer, reviewer or filter) for the task now."""
    lane = task.get('lane') or 'normal'
    if job != 'developer' and task.get('rounds', 0) >= HARDER_AFTER_FIXES:
        lane = 'hard'
    return lane_role(job, lane)


def verdicts(task):
    """`review=FAIL filter=PASS `: what was said about the task's present commit."""
    seen = task.get('reviews') or {}
    return ''.join(f"{stage}={seen[stage]['verdict']} " for stage in REVIEW_STAGES
                   if seen.get(stage) and seen[stage].get('head') == task.get('head'))


def next_step(cfg, data):
    """(word, detail): the one thing to do next. It depends only on the record, so a conductor
    that starts again in the middle of a Story goes on from the right place."""
    word, detail = _next(cfg, data)
    if data.get('armed') and not data.get('merged') and word not in ('ARMED', 'SYNC_FIRST'):
        return 'DISARM', f"run merge_gate.py --story {data['story']} --disarm, then: {word} {detail}".rstrip()
    return word, detail


def _next(cfg, data):
    blocked = data.get('blocked')
    if blocked:
        return 'BLOCKED', (f"reason={blocked['reason']} resume={blocked['resume']} "
                           f"step={blocked.get('step') or '-'} note={blocked.get('note') or '-'}")
    if data.get('state') in CLOSED:
        return 'CLOSED', data['state']
    jira = jira_on(cfg)
    if data.get('merged'):
        left = open_human(data)
        if left:
            return 'AFTER_MERGE', ','.join(t['key'] for t in left)
        if jira:
            result = data.get('result')
            if not result:
                return 'REPORT', 'result'
            for step in REPORT_STEPS:
                if step not in (result.get('reported') or {}):
                    return 'REPORT', f"{step} file={result['file']}"
            return 'REPORT', 'done'
        return 'CLOSE', f"--result merged pr={data.get('pr')}"
    if jira and data.get('sync_due', True):
        return 'SYNC_FIRST', 'run story.py sync'
    if not data.get('planned', bool(data.get('tasks'))):
        have = ','.join(t['key'] for t in data.get('tasks', []))
        return 'PLAN', f"split the Story into tasks, then run story.py planned; recorded so far: {have or 'none'}"
    for task in open_before_merge(data):
        if is_human(task):
            return 'WAIT_HUMAN', f"{task['key']} summary={task['summary']}"
        return 'NEXT', (f"{task['key']} status={task['status']} rounds={task['rounds']} "
                        f"lane={task.get('lane') or '-'} to={acting(task, STATUS_JOB[task['status']])} "
                        f"{verdicts(task)}summary={task['summary']}")
    if not data.get('pr'):
        return 'ALL_DONE', ''
    n, head = data['pr'], data.get('pr_head')
    if (cfg.get('doc_tasks') or {}).get('enabled') and data.get('docs_for') != work_snapshot(data):
        return 'REFRESH_DOCS', f'pr={n}'
    verify = last_result(data, 'verify', head)
    if data.get('verify_sent') == head and head:
        return 'VERIFY_SENT', f'pr={n} head={head}'
    if verify == 'FAIL':
        return 'FIX_NEEDED', f'from=verify pr={n} head={head}'
    if verify != 'PASS':
        return 'VERIFY', f"pr={n} head={head or 'the pull request head'}"
    final = last_result(data, 'final', head)
    if final == 'FAIL':
        return 'FIX_NEEDED', f'from=final pr={n} head={head}'
    if final != 'PASS':
        return 'FINAL_REVIEW', f'pr={n} head={head}'
    if armed_on_head(data):
        return 'ARMED', f'pr={n} head={head} run story.py merged; NOT_MERGED means wait for pr-watch'
    return 'GATE', f'pr={n} head={head}'


# ---------------------------------------------------------------- linked Jira work items

def relevant(cfg, linked):
    """Only Task and Bug items of the AI project count. The person's original Story, and anything
    in another project, never becomes work."""
    jira = cfg['jira']
    types = {jira['task_type'].lower(): jira['task_type'], jira['bug_type'].lower(): jira['bug_type']}
    prefix = jira['project'] + '-'
    return [dict(item, type=types[item['type'].lower()]) for item in linked
            if item['key'].startswith(prefix) and item['type'].lower() in types]


def classify(cfg, item):
    """(owner, after_merge, problem) from the labels. No owner label means `ai`."""
    names = cfg['jira']['labels']
    labels = {str(x).lower() for x in item.get('labels') or []}
    ai, human = names['ai'].lower() in labels, names['human'].lower() in labels
    after = names['after_merge'].lower() in labels
    owner = 'human' if human else 'ai'
    if ai and human:
        return owner, after, f"has both labels {names['ai']} and {names['human']}"
    if after and not human:
        return owner, after, f"{names['after_merge']} is only for a {names['human']} task"
    if human and item['type'] == cfg['jira']['bug_type']:
        return owner, after, f"{names['human']} is only for a {cfg['jira']['task_type']}"
    return owner, after, None


def compare_links(cfg, data, linked):
    """The Story's linked Task and Bug items against the record. Pure; changes nothing.

    new       items to add to the record (a person, or a lost reply, put them in Jira)
    late      items linked after auto-merge was armed: follow-up work, not part of this Story
    changed   {key: {field: value}} the record should take over from Jira
    behind    {key: status name Jira still shows} of reviewed tasks whose Done did not reach Jira
    problems  lines that stop the loop until someone fixes Jira
    """
    done_name = cfg['jira']['statuses']['done'].lower()
    recorded = {t['key']: t for t in data.get('tasks', [])}
    out = {'new': [], 'late': [], 'changed': {}, 'behind': {}, 'problems': []}
    seen = set()
    for item in relevant(cfg, linked):
        key = item['key']
        if key in seen:
            continue
        seen.add(key)
        owner, after, why = classify(cfg, item)
        jira_done = str(item.get('status') or '').lower() == done_name
        task = recorded.get(key)
        if not task and (armed_on_head(data) or data.get('merged')):
            out['late'].append(key)
            continue
        if why:
            out['problems'].append(f'LABEL_CONFLICT {key} {why}')
            continue
        if not task:
            if jira_done and owner == 'ai':
                out['problems'].append(f'DONE_WITHOUT_REVIEW {key} is Done in Jira but this Story never ran it')
                continue
            out['new'].append({'key': key, 'type': item['type'], 'summary': item.get('summary') or key,
                               'owner': owner, 'after_merge': after,
                               'status': 'done' if jira_done else 'todo'})
            continue
        if (task.get('owner', 'ai'), bool(task.get('after_merge'))) != (owner, after):
            if task['status'] != 'todo':
                out['problems'].append(f'OWNER_CHANGED {key} is already {task["status"]} as '
                                       f"{task.get('owner', 'ai')}")
                continue
            out['changed'].setdefault(key, {}).update(owner=owner, after_merge=after)
        if owner == 'human':
            status = 'done' if jira_done else 'todo'
            if task['status'] != status:
                out['changed'].setdefault(key, {})['status'] = status
        elif task['status'] == 'done' and not jira_done:
            out['behind'][key] = item.get('status')
            out['problems'].append(f'NOT_DONE_IN_JIRA {key} passed its reviews but Jira says '
                                   f"{item.get('status')}")
    for key, task in recorded.items():
        if key not in seen and not task.get('detached'):
            out['problems'].append(f"UNLINKED {key} is not linked to {data['story']}")
    return out


def compare_story(cfg, data, shown):
    """The Story's status in Jira against the record: (problem line or None, statuses to go through)."""
    due, seen, names = data.get('jira_status'), status_key(cfg, shown), cfg['jira']['statuses']
    if not due or seen == due:
        return None, []
    says = f"{data['story']} is {shown} in Jira, the record says {names[due]}"
    if seen == 'blocked':
        return f'BLOCKED_IN_JIRA {says}', []
    path = hops(STORY_MOVES, seen, due)
    return (f'STATUS_BEHIND {says}', path) if path else (f'STATUS_CONFLICT {says}', [])


# ---------------------------------------------------------------- where the time went

STEPS = ('implementing', 'review', 'filter', 'fixing')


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
                          and e['verdict'] == 'FAIL']}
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
    """Result Summary: what Jira hands back to the person who delegated the Story."""
    merged = data['merged']
    verified = next((r['head'] for r in reversed(data.get('pr_results', []))
                     if r['stage'] == 'verify' and r['verdict'] == 'PASS'), None)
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
