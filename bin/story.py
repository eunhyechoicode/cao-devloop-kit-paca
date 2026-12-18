#!/usr/bin/env python3
"""The conductor's record of each Story: its tasks, every review result, the pull request, why it
is stopped and the round counters. Only the conductor writes it (the merge gate adds that it armed
auto-merge); the merge gate, pr-watch and jira-dispatch read it.

Start
  story.py open         --story KEY --summary TEXT --branch NAME --base-sha SHA [--why TEXT] [--criterion TEXT ...]
                        [--story-id ID --delegation-id ID --jira-status NAME]
                        (takes the Story: refused unless Jira says Ready, the Delegation ID is new to
                         this machine and no other Story is open. With jira.rest set the script reads
                         Jira itself and needs none of the three Jira arguments)
  story.py describe     --story KEY [--why TEXT] [--criterion TEXT ...]

Work items
  story.py add-task     --story KEY --task KEY --summary TEXT [--type Task|Bug] [--source agent|manual]
                        [--owner ai|human] [--after-merge] [--lane normal|hard]
                        (record it right after creating it in Jira, before linking it. Adding a key twice
                         changes nothing. --after-merge: a person's task that can only happen after the merge.
                         --lane: which developer, reviewer and filter do an AI task)
  story.py sync         --story KEY [--links FILE]
                        (compare with the Task and Bug items linked to the Story in Jira: takes over what a
                         person added, lists what is wrong, and repeats a status change that did not reach
                         Jira. --links: the same list as JSON, when jira.rest is not set:
                         [{"key","type","status","labels":[...],"summary"}], the Story itself included)
  story.py planned      --story KEY     (every task of the Story is recorded and linked; `next` says PLAN until then)
  story.py drop-task    --story KEY --task KEY --note TEXT
                        (a person decided against it, or deleted it in Jira: it leaves the record. A done one
                         stays, because its reviews cover its commits, and no longer has to be linked)
  story.py next         --story KEY     (the one thing to do next, also after a restart)
  story.py task         --story KEY --task KEY --status implementing|review|filter|fixing|done
                        [--head SHA] [--base SHA] [--lane normal|hard]
                        (implementing: the task has a lane, or --lane gives it one. filter: the review is
                         recorded on the task head. done: the filter passed on that same base and head)
  story.py review       --story KEY --task KEY --stage review|filter --verdict PASS|FAIL --head SHA --report FILE

Pull request
  story.py pr           --story KEY --number N --head SHA
  story.py docs         --story KEY --head SHA          (the task records were written again)
  story.py verify       --story KEY --head SHA          (VERIFY is being sent for this head)
  story.py pr-result    --story KEY --stage verify|final --verdict PASS|FAIL|ENV_FAIL --head SHA --report FILE
                        (ENV_FAIL: the build machine failed, not the code; it counts no round)
  story.py ack          --story KEY --note TEXT [--comment-id ID]
                        (a message needed no dispatch; with --comment-id, a person's comment or review on
                         the pull request was read and handled, so the gate stops holding)

Stop and go on
  story.py block        --story KEY --reason REASON --note TEXT
                        (HUMAN_DECISION, HUMAN_APPROVAL, DEPENDENCY, INFRASTRUCTURE, AGENT_FAILURE, RETRY_LIMIT)
  story.py resume       --story KEY --note TEXT [--more-rounds N] [--merge-allowed]
                        (back to the step it stopped at. --merge-allowed: the user said that a commit on which
                         a person switched auto-merge off may merge after all)

Finish
  story.py merged       --story KEY     (GitHub merged it; stops with AFTER_MERGE while a person's task is open)
  story.py result       --story KEY [--tests TEXT]      (writes the Result Summary)
  story.py reported     --story KEY --step field|comment   (it is saved in Jira / on the pull request)
  story.py close        --story KEY --result merged|abandoned
                        (merged: refused with HUMAN_OPEN, exit 5, while a person's task is open, and with
                         REPORT_PENDING, exit 9, until the result is saved and the Jira Story is Done.
                         abandoned: only a stopped Story; it stays Blocked in Jira)

Look
  story.py human | show --story KEY,  story.py list
  story.py stats        --story KEY     (minutes by step, and which review sent a task back)

After a write, every Jira change that is now due is printed as `JIRA <KEY> -> <status>`: do those,
in order. Every write is atomic and locked, and appends to the Story's history. A round counter that
passes its limit (workplace.json limits) prints LIMIT_EXCEEDED, stops the Story with RETRY_LIMIT in
the same write and exits 4: no further fix is recorded until a person allows more rounds. What is
left for the conductor is its final check for that person (FINAL_CHECK).
"""
import argparse
import copy
import fcntl
import json
import os
import sys
import time
from contextlib import contextmanager

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'jira-dispatch'))
from workplace import jira_on, load, require_valid, rest_ready  # noqa: E402
from flow import (CLOSED, LANES, REASONS, REPORT_STEPS, RESUMABLE, REVIEW_STAGES, STATUS_JOB, STEPS,  # noqa: E402
                  STORY_MOVES, TASK_MOVES, TASK_STATUSES, TASK_TO_JIRA, acting, armed_on_head, compare_links,
                  compare_story, hops, is_human, next_step, open_before_merge, open_human, result_text,
                  status_key, timing, verify_rows, work_snapshot)
from dispatch_store import Claims, Refused  # noqa: E402
from jira_client import Jira, JiraError  # noqa: E402


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def stories_dir(cfg):
    path = os.path.join(cfg['state_dir'], 'stories')
    os.makedirs(path, exist_ok=True)
    return path


def story_path(cfg, key):
    if not key or '/' in key or key.startswith('.'):
        sys.exit(f'bad story key {key!r}')
    return os.path.join(stories_dir(cfg), f'{key}.json')


@contextmanager
def locked(cfg):
    lock_path = os.path.join(stories_dir(cfg), '.lock')
    with open(lock_path, 'w') as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def read_story(cfg, key, must_exist=True):
    path = story_path(cfg, key)
    if not os.path.exists(path):
        if must_exist:
            sys.exit(f'NO_STORY {key}\nhint: run `story.py open` first')
        return None
    with open(path) as fh:
        try:
            return json.load(fh)
        except ValueError as exc:
            sys.exit(f'state_corrupt:{path}:{exc}')


def write_story(cfg, data):
    path = story_path(cfg, data['story'])
    tmp = path + '.tmp'
    with open(tmp, 'w') as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def find_task(data, key):
    for task in data['tasks']:
        if task['key'] == key:
            return task
    sys.exit(f"NO_TASK {key} in {data['story']}\nhint: run `story.py add-task` first")


def on_task_commit(task, stage):
    """The stage's verdict was given on the task's present base and head."""
    seen = (task.get('reviews') or {}).get(stage)
    return bool(seen) and all(seen.get(k) == task.get(k) for k in ('base', 'head'))


def log(data, event, **fields):
    data.setdefault('history', []).append({'at': now(), 'event': event, **fields})
    data['updated_at'] = now()


def set_stage(data, status):
    """The Jira status the work has reached. A stopped Story stays Blocked and remembers where
    it goes on, for example when a verify result arrives after the stop. After the merge only
    `reported` moves it."""
    if data.get('merged'):
        return
    if data.get('blocked'):
        data['blocked']['resume'] = status
    else:
        data['jira_status'] = status


def limit_check(cfg, data, name, value):
    limit = cfg.get('limits', {}).get(name)
    if limit is None:
        return False
    limit += data.get('extra_rounds', 0)
    if value > limit:
        print(f'LIMIT_EXCEEDED {name}={value} limit={limit}')
        return True
    return False


def stop_at_limit(data, what):
    """Over a round limit the script stops the Story itself, so the loop cannot go on by oversight.
    The conductor adds its final check: `block` again with the same reason only replaces the note."""
    stop(data, 'RETRY_LIMIT', f"{what} The conductor's final check is not written yet.")
    return (f"BLOCKED {data['story']} reason=RETRY_LIMIT\n"
            f"FINAL_CHECK no fix goes out without a person's word. Read the last reports and the change, then "
            f"story.py block --story {data['story']} --reason RETRY_LIMIT --note \"<your final check>\"")


def record_armed(cfg, key, head):
    """Called by merge_gate.py once GitHub's auto-merge is on for this head (None: it is off)."""
    with locked(cfg):
        data = read_story(cfg, key)
        if (data.get('armed') or {}).get('head') == head:
            return   # known already (or off, and known to be off)
        if head:
            data['armed'] = {'head': head, 'at': now(), 'tasks': work_snapshot(data)}
            data['pr_head'] = head
        else:
            data.pop('armed', None)
        log(data, 'armed' if head else 'disarmed', head=head)
        write_story(cfg, data)


def record_switched_off(cfg, key, head):
    """Called by merge_gate.py when GitHub shows auto-merge off although the gate had switched it on
    and did not switch it off: a person stopped this head. Only their word starts it again
    (`resume --merge-allowed`)."""
    with locked(cfg):
        data = read_story(cfg, key)
        armed = data.pop('armed', None)
        if not armed:
            return
        if armed.get('head') == head:
            data['auto_merge_off'] = {'head': head, 'at': now()}
        log(data, 'switched-off', head=head)
        write_story(cfg, data)


def record_gate_wait(cfg, key):
    """The gate said WAIT: pr-watch wakes the conductor once more when the pull request is ready."""
    with locked(cfg):
        data = read_story(cfg, key)
        data['gate_wait'] = now()
        write_story(cfg, data)


# ---------------------------------------------------------------- what is due in Jira

def status_name(cfg, key):
    return cfg['jira']['statuses'][key]


def status_lines(cfg, key, path, fields=''):
    """One `JIRA` line per status on the way; the fields go with the last one."""
    return [f'JIRA {key} -> {status_name(cfg, step)}' + (fields if i == len(path) else '')
            for i, step in enumerate(path, 1)]


def blocked_fields(cfg, stopped):
    return f" | Blocked Reason={stopped['reason']} | Resume Status={status_name(cfg, stopped['resume'])}"


def jira_lines(cfg, before, after):
    """`JIRA` lines for every status this command changed. `sync` finds one that got lost."""
    if not jira_on(cfg):
        return []
    lines, old = [], {t['key']: t for t in (before or {}).get('tasks', [])}
    for task in after['tasks']:
        was = TASK_TO_JIRA[old.get(task['key'], {'status': 'todo'})['status']]
        due = TASK_TO_JIRA[task['status']]
        if not is_human(task) and due != was and task['key'] in old:
            lines += status_lines(cfg, task['key'], hops(TASK_MOVES, was, due) or [due])
    was, due = (before or {}).get('jira_status'), after.get('jira_status')
    stopped = after.get('blocked')
    if due != was or stopped != (before or {}).get('blocked'):
        fields = ''
        if stopped:
            fields = blocked_fields(cfg, stopped)
        elif (before or {}).get('blocked') or was == 'blocked':
            fields = ' | clear Blocked Reason and Resume Status'
        # After an AFTER_MERGE stop the Story stays Blocked in Jira until its result is saved.
        if not (due == 'blocked' and not stopped):
            lines += status_lines(cfg, after['story'], hops(STORY_MOVES, was, due) or [due], fields)
    return lines


# ---------------------------------------------------------------- taking a Story

def admitted(cfg, args, jira):
    """The Story's id and Delegation ID, after checking that it may start. Exits when it may not."""
    if not jira_on(cfg):
        return None, None
    conf = cfg['jira']
    if args.delegation_id == '-':   # how jira-dispatch writes "none"
        args.delegation_id = None
    if jira:
        try:
            seen = jira.story(args.story)
        except JiraError as exc:
            sys.exit(f'JIRA_UNREADABLE {args.story}: {exc}\nhint: nothing was recorded; try again')
    else:
        if not args.jira_status or (conf.get('require_delegation') and not args.delegation_id):
            sys.exit('REFUSED pass --story-id, --delegation-id and --jira-status as Jira shows them now')
        seen = {'key': args.story, 'id': args.story_id or '', 'project': args.story.rpartition('-')[0],
                'type': conf['story_type'], 'status': args.jira_status, 'delegation_id': args.delegation_id or ''}
    why = None
    if seen['project'] != conf['project']:
        why = f"project={seen['project']}, this team works on {conf['project']}"
    elif seen['type'].lower() != conf['story_type'].lower():
        why = f"type={seen['type']}, only a {conf['story_type']} starts a run"
    elif conf.get('require_ready', True) and seen['status'].lower() != conf['statuses']['ready'].lower():
        why = f"status={seen['status']}, not {conf['statuses']['ready']}"
    elif conf.get('require_delegation') and not seen['delegation_id']:
        why = 'it has no Delegation ID: a person delegates the original Story in Jira'
    if why:
        claims = Claims(cfg)
        with claims.locked():
            claims.drop(args.story)   # nothing started, so it may be delegated properly later
        sys.exit(f'NOT_ADMITTED {args.story} {why}')
    if args.delegation_id and str(args.delegation_id) != seen['delegation_id']:
        sys.exit(f"NOT_ADMITTED {args.story} delegation_id={seen['delegation_id']} in Jira, not {args.delegation_id}")
    return seen['id'], seen['delegation_id']


def do_open(cfg, args, jira):
    require_valid(cfg)
    if read_story(cfg, args.story, must_exist=False):
        sys.exit(f'EXISTS {args.story}\nhint: use `story.py next` to resume it')
    story_id, delegation_id = admitted(cfg, args, jira)
    data = {'story': args.story, 'summary': args.summary, 'branch': args.branch,
            'base_sha': args.base_sha, 'state': 'tasks', 'tasks': [], 'pr': None,
            'pr_rounds': 0, 'final_rounds': 0, 'pr_results': [], 'created_at': now(),
            'why': args.why or '', 'criteria': list(args.criterion), 'jira_status': 'in_progress',
            'sync_due': True, 'planned': False}
    if story_id:
        data['story_id'] = story_id
    if delegation_id:
        data['delegation_id'] = delegation_id
    log(data, 'open')
    claims = Claims(cfg)
    with claims.locked():
        try:
            claims.check(args.story, story_id, delegation_id)
        except Refused as exc:
            sys.exit(f'REFUSED {exc}')
        write_story(cfg, data)
        claims.put(args.story, story_id, delegation_id, 'accepted')
    return data


# ---------------------------------------------------------------- linked work items

def read_links(args, jira, key):
    """(linked work items, the Story's own status or None)"""
    if jira:
        try:
            return jira.linked_work(key), jira.story(key)['status']
        except JiraError as exc:
            sys.exit(f'JIRA_UNREADABLE {key}: {exc}')
    if not args.links:
        sys.exit('REFUSED pass --links FILE (jira.rest is not set, so this script cannot read Jira)')
    with open(args.links) as fh:
        try:
            rows = json.load(fh)
        except ValueError as exc:
            sys.exit(f'REFUSED {args.links} is not JSON: {exc}')
    for row in rows if isinstance(rows, list) else [None]:
        if not isinstance(row, dict) or not all(row.get(k) for k in ('key', 'type', 'status')) \
                or not isinstance(row.get('labels'), list):
            sys.exit('REFUSED --links needs a JSON list of {"key","type","status","labels":[...],"summary"}')
    return rows, next((r['status'] for r in rows if r['key'] == key), None)


def new_task(key, summary, kind='Task', source='agent', owner='ai', after_merge=False, status='todo', lane=None):
    return {'key': key, 'summary': summary, 'type': kind, 'source': source, 'status': status,
            'owner': owner, 'after_merge': bool(after_merge), 'lane': lane, 'base': None, 'head': None,
            'rounds': 0, 'reviews': {}}


def do_sync(cfg, data, linked, shown):
    found = compare_links(cfg, data, linked)
    problem, path = compare_story(cfg, data, shown) if shown else (None, [])
    if problem:
        found['problems'].append(problem)
    for item in found['new']:
        data['tasks'].append(new_task(item['key'], item['summary'], item['type'], 'manual', item['owner'],
                                      item['after_merge'], item['status']))
        print(f"NEW {item['key']} {item['type']} owner={item['owner']}"
              f"{' after-merge' if item['after_merge'] else ''} summary={item['summary']}")
    for key, change in found['changed'].items():
        find_task(data, key).update(change)
        print(f"CHANGED {key} " + ' '.join(f'{k}={v}' for k, v in change.items()))
    for key in found['late']:
        print(f'LATE {key} was linked after auto-merge was armed: it needs a follow-up Story')
    for line in found['problems']:
        print(line)
    for key, status in found['behind'].items():
        path_done = hops(TASK_MOVES, status_key(cfg, status), 'done') or ['done']
        print('\n'.join(status_lines(cfg, key, path_done)))
    if path:
        stopped = data.get('blocked')
        print('\n'.join(status_lines(cfg, data['story'], path, blocked_fields(cfg, stopped) if stopped else '')))
    data['sync_due'] = bool(found['problems'])
    data['links'] = {'at': now(), 'ok': not found['problems']}
    log(data, 'sync', new=[i['key'] for i in found['new']], problems=found['problems'])
    return found


# ---------------------------------------------------------------- command line

def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)

    def cmd(name, *required):
        p = sub.add_parser(name)
        for flag in ('--story',) + required:
            p.add_argument(flag, required=True)
        return p

    o = cmd('open', '--summary', '--branch', '--base-sha')
    for flag in ('--why', '--story-id', '--delegation-id', '--jira-status'):
        o.add_argument(flag)
    o.add_argument('--criterion', action='append', default=[])
    ds = cmd('describe')
    ds.add_argument('--why')
    ds.add_argument('--criterion', action='append', default=[])
    a = cmd('add-task', '--task', '--summary')
    a.add_argument('--type', choices=['Task', 'Bug'], default='Task')
    a.add_argument('--source', choices=['agent', 'manual'], default='agent')
    a.add_argument('--owner', choices=['ai', 'human'], default='ai')
    a.add_argument('--after-merge', action='store_true')
    a.add_argument('--lane', choices=LANES)
    cmd('sync').add_argument('--links')
    cmd('planned')
    cmd('drop-task', '--task', '--note')
    t = cmd('task', '--task')
    t.add_argument('--status', required=True, choices=TASK_STATUSES)
    t.add_argument('--head')
    t.add_argument('--base')
    t.add_argument('--lane', choices=LANES)
    r = cmd('review', '--task', '--head', '--report')
    r.add_argument('--stage', required=True, choices=REVIEW_STAGES)
    r.add_argument('--verdict', required=True, choices=['PASS', 'FAIL'])
    cmd('pr', '--head').add_argument('--number', required=True, type=int)
    cmd('docs', '--head')
    cmd('verify', '--head')
    pr = cmd('pr-result', '--head', '--report')
    pr.add_argument('--stage', required=True, choices=['verify', 'final'])
    pr.add_argument('--verdict', required=True, choices=['PASS', 'FAIL', 'ENV_FAIL'])
    cmd('ack', '--note').add_argument('--comment-id')
    cmd('block', '--note').add_argument('--reason', required=True, choices=[r for r in REASONS if r != 'AFTER_MERGE'])
    rs = cmd('resume', '--note')
    rs.add_argument('--more-rounds', type=int, default=0)
    rs.add_argument('--merge-allowed', action='store_true')
    cmd('merged')
    cmd('result').add_argument('--tests')
    cmd('reported').add_argument('--step', required=True, choices=REPORT_STEPS)
    cmd('close').add_argument('--result', required=True, choices=['merged', 'abandoned'])
    for name in ('show', 'next', 'human', 'stats'):
        cmd(name)
    sub.add_parser('list')
    return ap


def look(cfg, args):
    if args.cmd == 'list':
        for name in sorted(os.listdir(stories_dir(cfg))):
            if name.endswith('.json'):
                d = read_story(cfg, name[:-5])
                done = sum(1 for t in d['tasks'] if t['status'] == 'done')
                stopped = f" blocked={d['blocked']['reason']}" if d.get('blocked') else ''
                print(f"{d['story']} state={d['state']} tasks={done}/{len(d['tasks'])} pr={d.get('pr')} "
                      f"branch={d['branch']}{stopped}")
        return
    d = read_story(cfg, args.story)
    if args.cmd == 'show':
        print(json.dumps(d, indent=2, ensure_ascii=False))
    elif args.cmd == 'next':
        print(' '.join(x for x in next_step(cfg, d) if x))
    elif args.cmd == 'stats':
        minutes, rows = timing(d)
        steps = lambda row: ' '.join(f'{step}={row[step]:.1f}' for step in STEPS)
        print(f"STATS {d['story']} minutes={minutes:.1f} reviews_failed={sum(len(r['failed']) for r in rows)}")
        for r in rows:
            print(f"{r['key']} {steps(r)} failed={','.join(r['failed']) or '-'} summary={r['summary']}")
        print(f"TOTAL {steps({step: sum(r[step] for r in rows) for step in STEPS})}")
    else:
        rows = [t for t in d['tasks'] if is_human(t)]
        for t in rows:
            when = 'after-merge' if t.get('after_merge') else 'before-merge'
            print(f"HUMAN {t['key']} {when} status={t['status']} summary={t['summary']}")
        if not rows:
            print('NO_HUMAN_TASKS')


def github_pull(cfg, number):
    from gh_app import GitHubApp
    return GitHubApp(cfg).get(f'pulls/{number}')


def apply(cfg, args, data, jira, pull):
    """Change the record for one command. Returns (line to print, exit code)."""
    cmd = args.cmd
    if cmd == 'add-task':
        if any(t['key'] == args.task for t in data['tasks']):
            return f'ALREADY_ADDED {args.task}', 0
        if args.after_merge and args.owner != 'human':
            sys.exit('REFUSED --after-merge is only for --owner human')
        if armed_on_head(data) or data.get('merged'):
            sys.exit(f"REFUSED {args.story} is already armed or merged: make a follow-up Story\n"
                     'hint: for a defect in this pull request run merge_gate.py --disarm first')
        if args.lane and args.owner == 'human':
            sys.exit("REFUSED --lane is for an AI task: a person's task has no lane")
        data['tasks'].append(new_task(args.task, args.summary, args.type, args.source, args.owner, args.after_merge,
                                      lane=args.lane))
        data['sync_due'] = True
        log(data, 'add-task', task=args.task, type=args.type, source=args.source, owner=args.owner, lane=args.lane)
        return f'ADDED {args.task} (link it to {args.story} now)' if jira_on(cfg) else f'ADDED {args.task}', 0

    if cmd == 'sync':
        if not jira_on(cfg):
            return 'SYNC_SKIPPED jira is off', 0
        found = do_sync(cfg, data, *read_links(args, jira, args.story))
        if found['problems']:
            return f"SYNC_PROBLEMS {len(found['problems'])}", 10
        return f"SYNCED tasks={len(data['tasks'])} new={len(found['new'])}", 0

    if cmd == 'planned':
        if not data['tasks']:
            sys.exit(f'REFUSED {args.story} has no tasks yet')
        if jira_on(cfg) and data.get('sync_due', True):
            sys.exit('REFUSED run story.py sync first: every task has to be linked')
        data['planned'] = True
        log(data, 'planned')
        return f"PLANNED {args.story} tasks={len(data['tasks'])}", 0

    if cmd == 'drop-task':
        task = find_task(data, args.task)
        kept = task['status'] == 'done'
        if kept:
            task['detached'] = args.note
        else:
            data['tasks'].remove(task)   # commits it left behind are unreviewed: the gate names them
        data['sync_due'] = True
        log(data, 'drop-task', task=args.task, note=args.note, status=task['status'], head=task.get('head'))
        return f'DROPPED {args.task}' + (' (done: it stays in the record)' if kept else ''), 0

    if cmd == 'task':
        task, code = find_task(data, args.task), 0
        if is_human(task) and args.status not in ('todo', 'done'):
            sys.exit(f"REFUSED {args.task} is a person's task: only todo or done")
        if not is_human(task) and args.status in ('implementing', 'fixing') and data.get('blocked'):
            sys.exit(f"REFUSED {args.story} is blocked ({data['blocked']['reason']}): run story.py resume first")
        if args.lane:
            if is_human(task) or task['status'] != 'todo' or args.status != 'implementing':
                sys.exit('REFUSED --lane goes with --status implementing of an AI task that has not started')
            task['lane'] = args.lane
        if args.status == 'implementing' and not is_human(task) and not task.get('lane'):
            sys.exit(f'REFUSED {args.task} has no lane yet: add --lane normal or --lane hard')
        if args.status == 'review' and not is_human(task) \
                and not ((args.base or task.get('base')) and (args.head or task.get('head'))):
            sys.exit('REFUSED review needs --base and --head: what the reviewer and the filter look at')
        if (args.base or args.head) and args.status != 'review':
            sys.exit('REFUSED --base and --head go with --status review: the review starts again on them')
        if args.status == 'fixing':
            if limit_check(cfg, data, 'task_review_rounds', task['rounds'] + 1):
                return stop_at_limit(data, f"{args.task} was sent back {task['rounds']} times and is still "
                                           'not through the review.'), 4
            task['rounds'] += 1
        span = f"{(task.get('base') or '?')[:12]}..{(task.get('head') or '?')[:12]}"
        if args.status == 'filter' and not is_human(task) and not on_task_commit(task, 'review'):
            sys.exit(f'REFUSED the filter reads the review report: no review recorded on {span}')
        if args.status == 'done' and not is_human(task):
            missing = [] if on_task_commit(task, 'review') else ['review']
            if not on_task_commit(task, 'filter') or task['reviews']['filter'].get('verdict') != 'PASS':
                missing.append('filter PASS')
            if missing:
                sys.exit(f"REFUSED {args.task} cannot be done: {', '.join(missing)} missing on {span}\n"
                         'hint: the review and then the filter, both on the same base and head; '
                         'the filter must pass')
        task['status'] = args.status
        if args.head:
            task['head'] = args.head
        if args.base:
            task['base'] = args.base
        if args.status == 'done':
            data['sync_due'] = True
            if data.get('pr') and not is_human(task):
                data['pr_head'] = task['head']   # earlier verify and final results no longer count
        elif not is_human(task) and args.status != 'todo':
            set_stage(data, 'in_progress')   # also a Bug found while the pull request was open
        log(data, 'task', task=args.task, status=args.status, head=args.head)
        to = '' if is_human(task) or args.status == 'done' else f" to={acting(task, STATUS_JOB[args.status])}"
        return f"TASK {args.task} status={args.status} rounds={task['rounds']}{to}", code

    if cmd == 'review':
        task = find_task(data, args.task)
        if task.get('head') and args.head != task['head']:
            sys.exit(f"STALE review for {args.task}: head {args.head[:12]} != task head {task['head'][:12]}")
        by = acting(task, 'reviewer' if args.stage == 'review' else 'filter')
        task['reviews'][args.stage] = {'verdict': args.verdict, 'base': task.get('base'), 'head': args.head,
                                       'report': args.report, 'by': by, 'at': now()}
        log(data, 'review', task=args.task, stage=args.stage, verdict=args.verdict, head=args.head, by=by)
        return f'REVIEW {args.task} {args.stage}={args.verdict}', 0

    if cmd == 'describe':
        if args.why is not None:
            data['why'] = args.why
        if args.criterion:
            data['criteria'] = list(args.criterion)
        log(data, 'describe')
        return f"DESCRIBED {args.story} criteria={len(data.get('criteria') or [])}", 0

    if cmd == 'pr':
        if data.get('pr') and data['pr'] != args.number:
            sys.exit(f"REFUSED {args.story} already has pull request #{data['pr']}")
        data.update(pr=args.number, state='pr', pr_head=args.head, docs_for=work_snapshot(data))
        log(data, 'pr', number=args.number, head=args.head)
        return f'PR {args.story} #{args.number}', 0

    if cmd in ('docs', 'verify', 'pr-result', 'merged') and not data.get('pr'):
        sys.exit(f'NO_PR {args.story}\nhint: run `story.py pr` first')

    if cmd == 'docs':
        data.update(pr_head=args.head, docs_for=work_snapshot(data))
        log(data, 'docs', head=args.head)
        return f'DOCS {args.story} head={args.head}', 0

    if cmd == 'verify':
        left = [t['key'] for t in open_before_merge(data)]
        if left:
            sys.exit(f"REFUSED not done yet: {','.join(left)}")
        if data.get('blocked'):
            sys.exit(f"REFUSED {args.story} is blocked ({data['blocked']['reason']}): run story.py resume first")
        if jira_on(cfg) and data.get('sync_due', True):
            sys.exit('REFUSED run story.py sync first: someone may have linked more work')
        if (cfg.get('doc_tasks') or {}).get('enabled') and data.get('docs_for') != work_snapshot(data):
            sys.exit('REFUSED the task records are older than the tasks: send REFRESH_DOCS first')
        data.update(pr_head=args.head, verify_sent=args.head)
        set_stage(data, 'testing')
        log(data, 'verify', head=args.head)
        return f"VERIFY pr={data['pr']} story={args.story} head={args.head}", 0

    if cmd == 'pr-result':
        code, stopped = 0, ''
        if data.get('pr_head') and args.head != data['pr_head']:
            sys.exit(f"STALE {args.stage} result: head {args.head[:12]} != {data['pr_head'][:12]}")
        if args.verdict == 'ENV_FAIL' and args.stage != 'verify':
            sys.exit('REFUSED ENV_FAIL is only for --stage verify')
        data['pr_results'].append({'stage': args.stage, 'verdict': args.verdict, 'head': args.head,
                                   'report': args.report, 'at': now()})
        if args.stage == 'verify':
            data.pop('verify_sent', None)
        if args.verdict == 'FAIL':
            key = 'pr_rounds' if args.stage == 'verify' else 'final_rounds'
            data[key] += 1
            if limit_check(cfg, data, 'pr_fix_rounds' if key == 'pr_rounds' else 'final_review_rounds', data[key]):
                what = 'the build and test check' if args.stage == 'verify' else 'the acceptance review'
                stopped, code = '\n' + stop_at_limit(data, f'The pull request failed {what} {data[key]} times.'), 4
        if args.verdict != 'ENV_FAIL':
            set_stage(data, 'in_progress' if args.verdict == 'FAIL' else 'review')
        log(data, 'pr-result', stage=args.stage, verdict=args.verdict, head=args.head)
        return (f"PR_RESULT {args.stage}={args.verdict} pr_rounds={data['pr_rounds']} "
                f"final_rounds={data['final_rounds']}{stopped}"), code

    if cmd == 'ack':
        if args.comment_id:
            data.setdefault('acked_comments', []).append(str(args.comment_id))
        log(data, 'ack', note=args.note, comment_id=args.comment_id)
        return 'ACK', 0

    if cmd == 'block':
        stop(data, args.reason, args.note)
        return f'BLOCKED {args.story} reason={args.reason}', 0

    if cmd == 'resume':
        blocked = data.get('blocked')
        if not blocked:
            sys.exit(f'REFUSED {args.story} is not blocked')
        left = [t['key'] for t in open_human(data)] if data.get('merged') else []
        if blocked['reason'] == 'AFTER_MERGE' and left:
            sys.exit(f"HUMAN_OPEN {','.join(left)}")
        data['blocked'] = None
        data['extra_rounds'] = data.get('extra_rounds', 0) + max(0, args.more_rounds)
        log(data, 'resume', reason=blocked['reason'], note=args.note)
        if not data.get('merged'):
            data['jira_status'] = blocked['resume']
            data['sync_due'] = True          # the answer may have been given in Jira
            data.pop('verify_sent', None)    # and the request may have died with its agent
            if args.merge_allowed:
                data.pop('auto_merge_off', None)
        elif left:
            stop(data, 'AFTER_MERGE', 'after the merge: ' + ', '.join(left))
        return (f"RESUMED {args.story} reason={blocked['reason']} step={blocked.get('step') or '-'}"
                + (f" waiting_for={','.join(left)}" if left else '')), 0

    if cmd == 'merged':
        seen = pull(data['pr'])
        if not seen.get('merged'):
            sys.exit(f"NOT_MERGED pr={data['pr']} state={seen.get('state')}")
        if not data.get('merged'):
            data['merged'] = {'head': seen['head']['sha'], 'commit': seen.get('merge_commit_sha'),
                              'at': seen.get('merged_at')}
            data['pr_head'] = seen['head']['sha']
            data['blocked'] = None
            log(data, 'merged', head=data['merged']['head'])
        left = open_human(data)
        if left:
            stop(data, 'AFTER_MERGE', 'after the merge: ' + ', '.join(t['key'] for t in left))
        return (f"MERGED {args.story} pr={data['pr']} commit={(data['merged']['commit'] or '')[:12]}"
                + (f" waiting_for={','.join(t['key'] for t in left)}" if left else '')), 0

    if cmd == 'result':
        return write_result(cfg, data, args.tests), 0

    if cmd == 'reported':
        result = data.get('result')
        if not result:
            sys.exit('REFUSED run story.py result first')
        field = cfg['jira'].get('fields', {}).get('result_summary') if jira_on(cfg) else None
        if args.step == 'field' and jira and field:
            try:
                value = json.dumps(jira.field(args.story, field))
            except JiraError as exc:
                sys.exit(f'JIRA_UNREADABLE {args.story}: {exc}')
            if f"/pull/{data['pr']}" not in value:
                sys.exit(f'REFUSED Result Summary of {args.story} in Jira does not hold this result yet')
        result.setdefault('reported', {})[args.step] = now()
        if all(s in result['reported'] for s in REPORT_STEPS):
            data['jira_status'] = 'done'
        log(data, 'reported', step=args.step)
        return f'REPORTED {args.story} {args.step}', 0

    if cmd == 'close':
        left = open_human(data)
        if args.result == 'abandoned' and data.get('merged'):
            sys.exit(f'REFUSED {args.story} is merged: finish its report instead')
        if args.result == 'abandoned' and data.get('armed'):
            sys.exit(f'REFUSED auto-merge is on: run merge_gate.py --story {args.story} --disarm first')
        if args.result == 'abandoned' and jira_on(cfg) and not data.get('blocked'):
            sys.exit(f'REFUSED stop {args.story} first (block --reason HUMAN_DECISION): it stays Blocked in Jira')
        if args.result == 'merged' and left:
            print(f"HUMAN_OPEN {','.join(t['key'] for t in left)}")
            print('hint: the Story stays Blocked (AFTER_MERGE) until the person has done these', file=sys.stderr)
            sys.exit(5)
        if args.result == 'merged' and jira_on(cfg):
            missing = [s for s in REPORT_STEPS if s not in ((data.get('result') or {}).get('reported') or {})]
            if not data.get('merged') or missing:
                print(f"REPORT_PENDING {','.join(missing) or 'merged'}")
                sys.exit(9)
            if jira:
                try:
                    status = jira.story(args.story)['status']
                except JiraError as exc:
                    sys.exit(f'JIRA_UNREADABLE {args.story}: {exc}')
                if status.lower() != cfg['jira']['statuses']['done'].lower():
                    print(f'REPORT_PENDING {args.story} is {status} in Jira')
                    sys.exit(9)
        data['state'] = args.result
        data['blocked'] = None
        log(data, 'close', result=args.result)
        return f'CLOSED {args.story} {args.result}', 0
    raise AssertionError(cmd)


def stop(data, reason, note):
    """Stop the Story. `state` stays as it is, so pr-watch keeps watching an open pull request."""
    prev = data.get('blocked') or {}
    current = data.get('jira_status')
    resume = prev.get('resume') or (current if current in RESUMABLE else 'in_progress')
    if data.get('merged'):
        resume = 'done'   # whatever stops it now, nothing is built again
    busy = next((t for t in data['tasks'] if t['status'] not in ('todo', 'done')), None)
    # The same reason again is the same stop with a better note: pr-watch alerts once for each `at`.
    since = (prev.get('at') if prev.get('reason') == reason else None) or now()
    data['blocked'] = {
        'reason': reason, 'note': note, 'at': since, 'resume': resume,
        'step': prev.get('step') or (f"{busy['key']}:{busy['status']}" if busy else
                                     ('after-merge' if data.get('merged') else 'pr' if data.get('pr') else 'tasks')),
        'task': busy['key'] if busy else None,
        'head': (busy or {}).get('head') or data.get('pr_head'), 'pr': data.get('pr'),
    }
    data['jira_status'] = 'blocked'
    log(data, 'block', reason=reason, note=note)


def write_result(cfg, data, tests):
    from leak_check import scan_text
    if not data.get('merged'):
        sys.exit(f"REFUSED {data['story']} is not merged: run story.py merged first")
    left = open_human(data)
    if left:
        sys.exit(f"HUMAN_OPEN {','.join(t['key'] for t in left)}")
    if not tests:
        passed = next((r for r in reversed(data['pr_results'])
                       if r['stage'] == 'verify' and r['verdict'] == 'PASS'), None)
        if passed and os.path.exists(passed['report']):
            with open(passed['report'], encoding='utf-8', errors='replace') as fh:
                tests = '; '.join(verify_rows(fh.read()))
    if not tests:
        sys.exit('REFUSED no test results found in the verify report: pass --tests "<what ran and how it ended>"')
    text = result_text(cfg, data, tests)
    hits = scan_text(text)
    if hits:
        sys.exit(f"REFUSED leak_check: {', '.join(sorted({k for k, _ in hits}))} in the result\n"
                 'hint: pass --tests without local paths, addresses, tokens or e-mail addresses')
    folder = os.path.join(cfg['state_dir'], 'reports', data['story'])
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, 'result-summary.md')
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(text)
    reported = (data.get('result') or {}).get('reported') or {}
    data['result'] = {'file': path, 'at': now(), 'reported': reported}
    log(data, 'result')
    return f'RESULT {path}'


def main(argv=None, cfg=None, jira=None, pull=None):
    """`jira` and `pull` are only passed by the tests; a real run reads Jira and GitHub."""
    args = parser().parse_args(argv)
    cfg = cfg or load()
    if args.cmd in ('list', 'show', 'next', 'human', 'stats'):
        look(cfg, args)
        return
    if jira is None and rest_ready(cfg):
        jira = Jira(cfg)
    with locked(cfg):
        if args.cmd == 'open':
            before, data = None, do_open(cfg, args, jira)
            out, code = f'OPENED {args.story} branch={args.branch}', 0
        else:
            data = read_story(cfg, args.story)
            if data.get('state') in CLOSED and args.cmd != 'ack':
                sys.exit(f"REFUSED {args.story} is closed ({data['state']}): new work is a new Story")
            before = copy.deepcopy(data)
            out, code = apply(cfg, args, data, jira, pull or (lambda n: github_pull(cfg, n)))
            if next_step(cfg, data)[0] == 'DISARM':
                print(f'DISARM run merge_gate.py --story {args.story} --disarm now: auto-merge is still on')
            write_story(cfg, data)
        # The conductor's last action, for pr-watch's "conductor idle without acting" check.
        with open(os.path.join(cfg['state_dir'], 'conductor-last-action'), 'w') as fh:
            fh.write(now() + '\n')
    print(out)
    for line in jira_lines(cfg, before, data):
        print(line)
    sys.exit(code)


if __name__ == '__main__':
    main()
