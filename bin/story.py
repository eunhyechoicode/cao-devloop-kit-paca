#!/usr/bin/env python3
"""The conductor's record of each Story: its tasks, every review result, the pull request and
the round counters. Only the conductor writes it; the merge gate and pr-watch read it.

  story.py open         --story KEY --summary TEXT --branch NAME --base-sha SHA [--why TEXT] [--criterion TEXT ...]
  story.py describe     --story KEY [--why TEXT] [--criterion TEXT ...]   (the Story's why and acceptance
                        criteria, as written in Jira; story_doc.py puts them on the Story page)
  story.py add-task     --story KEY --task KEY --summary TEXT [--owner ai|human] [--after-merge]
                        (owner human: a person does it in Jira; --after-merge: it can only happen
                         after the merge, so it does not block the pull request)
  story.py task         --story KEY --task KEY --status implementing|review1|review2|fixing|done [--head SHA] [--base SHA]
  story.py review       --story KEY --task KEY --stage review1|review2 --verdict PASS|FAIL --head SHA --report FILE
  story.py pr           --story KEY --number N
  story.py pr-result    --story KEY --stage verify|final --verdict PASS|FAIL --head SHA --report FILE
  story.py ack          --story KEY --note TEXT [--comment-id ID]
                        (record that a message needed no dispatch; with --comment-id, that an owner
                         comment on the pull request was read and handled, so the gate stops holding)
  story.py close        --story KEY --result merged|abandoned   (merged is refused while a human
                        sub-task is open: HUMAN_OPEN, exit 5)
  story.py human        --story KEY                      (the human sub-tasks and whether each is done)
  story.py show         --story KEY
  story.py list
  story.py next         --story KEY                      (the next task that is not done: NEXT for an
                        AI task, WAIT_HUMAN for a person's task; ALL_DONE when nothing before the
                        merge is left)

Every write is atomic and locked, and appends to the story's history. A round counter that
passes its limit (workplace.json limits) prints LIMIT_EXCEEDED and exits 4, so the conductor
stops and asks the user instead of looping.
"""
import argparse
import fcntl
import json
import os
import sys
import time
from contextlib import contextmanager

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from workplace import load  # noqa: E402

TASK_STATUSES = ('todo', 'implementing', 'review1', 'review2', 'fixing', 'done')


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


def log(data, event, **fields):
    data.setdefault('history', []).append({'at': now(), 'event': event, **fields})
    data['updated_at'] = now()


def limit_check(cfg, name, value):
    limit = cfg.get('limits', {}).get(name)
    if limit is not None and value > limit:
        print(f'LIMIT_EXCEEDED {name}={value} limit={limit}')
        print('hint: stop this story and ask the user how to proceed', file=sys.stderr)
        return True
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    o = sub.add_parser('open')
    o.add_argument('--story', required=True)
    o.add_argument('--summary', required=True)
    o.add_argument('--branch', required=True)
    o.add_argument('--base-sha', required=True)
    o.add_argument('--why')
    o.add_argument('--criterion', action='append', default=[])
    ds = sub.add_parser('describe')
    ds.add_argument('--story', required=True)
    ds.add_argument('--why')
    ds.add_argument('--criterion', action='append', default=[])
    a = sub.add_parser('add-task')
    a.add_argument('--story', required=True)
    a.add_argument('--task', required=True)
    a.add_argument('--summary', required=True)
    a.add_argument('--owner', choices=['ai', 'human'], default='ai')
    a.add_argument('--after-merge', action='store_true')
    t = sub.add_parser('task')
    t.add_argument('--story', required=True)
    t.add_argument('--task', required=True)
    t.add_argument('--status', required=True, choices=TASK_STATUSES)
    t.add_argument('--head')
    t.add_argument('--base')
    r = sub.add_parser('review')
    r.add_argument('--story', required=True)
    r.add_argument('--task', required=True)
    r.add_argument('--stage', required=True, choices=['review1', 'review2'])
    r.add_argument('--verdict', required=True, choices=['PASS', 'FAIL'])
    r.add_argument('--head', required=True)
    r.add_argument('--report', required=True)
    p = sub.add_parser('pr')
    p.add_argument('--story', required=True)
    p.add_argument('--number', required=True, type=int)
    pr = sub.add_parser('pr-result')
    pr.add_argument('--story', required=True)
    pr.add_argument('--stage', required=True, choices=['verify', 'final'])
    pr.add_argument('--verdict', required=True, choices=['PASS', 'FAIL'])
    pr.add_argument('--head', required=True)
    pr.add_argument('--report', required=True)
    k = sub.add_parser('ack')
    k.add_argument('--story', required=True)
    k.add_argument('--note', required=True)
    k.add_argument('--comment-id')
    c = sub.add_parser('close')
    c.add_argument('--story', required=True)
    c.add_argument('--result', required=True, choices=['merged', 'abandoned'])
    for name in ('show', 'next', 'human'):
        x = sub.add_parser(name)
        x.add_argument('--story', required=True)
    sub.add_parser('list')
    args = ap.parse_args()
    cfg = load()

    if args.cmd == 'list':
        for name in sorted(os.listdir(stories_dir(cfg))):
            if name.endswith('.json'):
                d = read_story(cfg, name[:-5])
                done = sum(1 for t in d['tasks'] if t['status'] == 'done')
                print(f"{d['story']} state={d['state']} tasks={done}/{len(d['tasks'])} pr={d.get('pr')} branch={d['branch']}")
        return
    if args.cmd == 'show':
        print(json.dumps(read_story(cfg, args.story), indent=2, ensure_ascii=False))
        return
    if args.cmd == 'next':
        d = read_story(cfg, args.story)
        for task in d['tasks']:
            if task['status'] == 'done' or task.get('after_merge'):
                continue
            if task.get('owner') == 'human':
                print(f"WAIT_HUMAN {task['key']} summary={task['summary']}")
            else:
                print(f"NEXT {task['key']} status={task['status']} rounds={task['rounds']} summary={task['summary']}")
            return
        print('ALL_DONE')
        return
    if args.cmd == 'human':
        d = read_story(cfg, args.story)
        rows = [t for t in d['tasks'] if t.get('owner') == 'human']
        for t in rows:
            when = 'after-merge' if t.get('after_merge') else 'before-merge'
            print(f"HUMAN {t['key']} {when} status={t['status']} summary={t['summary']}")
        if not rows:
            print('NO_HUMAN_TASKS')
        return

    with locked(cfg):
        if args.cmd == 'open':
            if read_story(cfg, args.story, must_exist=False):
                sys.exit(f'EXISTS {args.story}\nhint: use `story.py show` to resume it')
            data = {'story': args.story, 'summary': args.summary, 'branch': args.branch,
                    'base_sha': args.base_sha, 'state': 'tasks', 'tasks': [], 'pr': None,
                    'pr_rounds': 0, 'final_rounds': 0, 'pr_results': [], 'created_at': now(),
                    'why': args.why or '', 'criteria': list(args.criterion)}
            log(data, 'open')
            write_story(cfg, data)
            print(f'OPENED {args.story} branch={args.branch}')
            return
        data = read_story(cfg, args.story)
        exit_code = 0
        if args.cmd == 'add-task':
            if any(t['key'] == args.task for t in data['tasks']):
                sys.exit(f'EXISTS task {args.task}')
            if args.after_merge and args.owner != 'human':
                sys.exit('REFUSED --after-merge is only for --owner human')
            data['tasks'].append({'key': args.task, 'summary': args.summary, 'status': 'todo',
                                  'owner': args.owner, 'after_merge': bool(args.after_merge),
                                  'base': None, 'head': None, 'rounds': 0, 'reviews': {}})
            log(data, 'add-task', task=args.task)
            out = f'ADDED {args.task}'
        elif args.cmd == 'task':
            task = find_task(data, args.task)
            if args.status == 'fixing':
                task['rounds'] += 1
                if limit_check(cfg, 'task_review_rounds', task['rounds']):
                    exit_code = 4
            if task.get('owner') == 'human' and args.status not in ('todo', 'done'):
                sys.exit(f"REFUSED {args.task} is a person's task: only todo or done")
            if args.status == 'done' and task.get('owner') != 'human':
                missing = [s for s in ('review1', 'review2')
                           if task['reviews'].get(s, {}).get('verdict') != 'PASS'
                           or task['reviews'][s].get('head') != task.get('head')]
                if missing:
                    sys.exit(f"REFUSED {args.task} cannot be done: {', '.join(missing)} not PASS on head "
                             f"{(task.get('head') or '?')[:12]}\nhint: both task reviews must pass on the same head")
            task['status'] = args.status
            if args.head:
                task['head'] = args.head
            if args.base:
                task['base'] = args.base
            log(data, 'task', task=args.task, status=args.status, head=args.head)
            out = f"TASK {args.task} status={args.status} rounds={task['rounds']}"
        elif args.cmd == 'review':
            task = find_task(data, args.task)
            if task.get('head') and args.head != task['head']:
                sys.exit(f"STALE review for {args.task}: head {args.head[:12]} != task head {task['head'][:12]}")
            task['reviews'][args.stage] = {'verdict': args.verdict, 'head': args.head,
                                           'report': args.report, 'at': now()}
            log(data, 'review', task=args.task, stage=args.stage, verdict=args.verdict, head=args.head)
            out = f'REVIEW {args.task} {args.stage}={args.verdict}'
        elif args.cmd == 'describe':
            if args.why is not None:
                data['why'] = args.why
            if args.criterion:
                data['criteria'] = list(args.criterion)
            log(data, 'describe')
            out = f"DESCRIBED {args.story} criteria={len(data.get('criteria') or [])}"
        elif args.cmd == 'pr':
            data['pr'] = args.number
            data['state'] = 'pr'
            log(data, 'pr', number=args.number)
            out = f'PR {args.story} #{args.number}'
        elif args.cmd == 'pr-result':
            data['pr_results'].append({'stage': args.stage, 'verdict': args.verdict, 'head': args.head,
                                       'report': args.report, 'at': now()})
            if args.verdict == 'FAIL':
                key = 'pr_rounds' if args.stage == 'verify' else 'final_rounds'
                data[key] += 1
                if limit_check(cfg, 'pr_fix_rounds' if key == 'pr_rounds' else 'final_review_rounds', data[key]):
                    exit_code = 4
            log(data, 'pr-result', stage=args.stage, verdict=args.verdict, head=args.head)
            out = f"PR_RESULT {args.stage}={args.verdict} pr_rounds={data['pr_rounds']} final_rounds={data['final_rounds']}"
        elif args.cmd == 'ack':
            if args.comment_id:
                data.setdefault('acked_comments', []).append(str(args.comment_id))
            log(data, 'ack', note=args.note, comment_id=args.comment_id)
            out = 'ACK'
        elif args.cmd == 'close':
            open_human = [t['key'] for t in data['tasks'] if t.get('owner') == 'human' and t['status'] != 'done']
            if args.result == 'merged' and open_human:
                print(f"HUMAN_OPEN {','.join(open_human)}")
                print('hint: Jira Story to Needs Human; close it after the person has done these', file=sys.stderr)
                sys.exit(5)
            data['state'] = args.result
            log(data, 'close', result=args.result)
            out = f'CLOSED {args.story} {args.result}'
        write_story(cfg, data)
        # The conductor's last action, for pr-watch's "conductor idle without acting" check.
        with open(os.path.join(cfg['state_dir'], 'conductor-last-action'), 'w') as fh:
            fh.write(now() + '\n')
        print(out)
        sys.exit(exit_code)


if __name__ == '__main__':
    main()
