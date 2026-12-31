"""The tasks of a Story: the commands add-task, sync, planned, drop-task, task and review of devloop story. Library
only."""
import sys

from commands.story_commands.board import reading, writing_first
from commands.story_commands.limits import limit_check, stop_at_limit
from shared.paca.api import Paca
from shared.settings import board_on
from shared.story.compare_subtasks import compare_links
from shared.story.read_board import is_set_back, read_story, read_subtasks_and_status
from shared.story.record_questions import armed_on_head, is_human, open_human, taken_by_person
from shared.story.records import add_to_history, now, write_record
from shared.story.status import ReviewStage, StopReason, TaskOwner, TaskSource, TaskStatus, Verdict
from shared.story.stops import end_stop, stop_besides_refinement
from shared.story.story_on_board import compare_story, status_name, stopped_on_board
from shared.story.task_status import STATUS_JOB, acting
from shared.story.timing import STEPS
from shared.team.roles import Job


def find_task(data, key):
    for task in data['tasks']:
        if task['key'] == key:
            return task
    sys.exit(f"NO_TASK {key} in {data['story']}\nhint: run `devloop story add-task` first")


def on_task_commit(task, stage):
    """The stage's verdict was given on the task's present base and head."""
    review = (task.get('reviews') or {}).get(stage)
    return bool(review) and all(review.get(k) == task.get(k) for k in ('base', 'head'))


def new_task(key, summary, kind='Task', source=TaskSource.AGENT, owner=TaskOwner.AI, after_merge=False,
             status=TaskStatus.TODO, lane=None):
    return {'key': key, 'summary': summary, 'type': kind, 'source': source, 'status': status,
            'owner': owner, 'after_merge': bool(after_merge), 'lane': lane, 'base': None, 'head': None,
            'rounds': 0, 'reviews': {}}


def do_add_task(cfg, args, data):
    if any(t['key'] == args.task for t in data['tasks']):
        return f'ALREADY_ADDED {args.task}', 0
    if args.after_merge and args.owner != TaskOwner.HUMAN:
        sys.exit('REFUSED --after-merge is only for --owner human')
    if armed_on_head(data) or data.get('merged'):
        sys.exit(f"REFUSED {args.story} is already armed or merged: make a follow-up Story\n"
                 'hint: for a defect in this pull request run devloop merge_gate --disarm first')
    if args.lane and args.owner == TaskOwner.HUMAN:
        sys.exit("REFUSED --lane is for an AI task: a person's task has no lane")
    data['tasks'].append(new_task(args.task, args.summary, args.type, args.source, args.owner, args.after_merge,
                                  lane=args.lane))
    data['sync_due'] = True
    add_to_history(data, 'add-task', task=args.task, type=args.type, source=args.source, owner=args.owner,
                   lane=args.lane)
    return f'ADDED {args.task} (a subtask of {args.story})' if board_on(cfg) else f'ADDED {args.task}', 0


def end_refinement(cfg, data):
    """End the stop of a person who has set the status back. A stop under it is then the one that is open."""
    with reading(data['story']):
        story = read_story(cfg, data, Paca(cfg))
    if not is_set_back(cfg, data, story):
        return
    board = data['board']
    board['seen']['status'] = story['status']      # the person's word also settles a write of it without an answer
    if board.get('sent', {}).get('field') == 'status':
        del board['sent']
    data.update(blocked=stop_besides_refinement(data), sync_due=True)
    add_to_history(data, 'resume', reason=StopReason.REFINEMENT, note=f"set to {story['status']!r} again")
    write_record(cfg, data)
    print(f"RESUMED {data['story']} reason=REFINEMENT")


def take_over_board(cfg, data, linked, shown):
    """Take over what a person added or changed there, and print what is wrong. Returns what compare_links() found."""
    links = compare_links(cfg, data, linked)
    problem, _ = compare_story(cfg, data, shown)
    kept = data['board'].get('kept')
    if kept and shown == status_name(cfg, data['board_status']):
        data['board']['seen']['status'] = shown      # a person gave it the status of the record after all
        del data['board']['kept']
    elif problem and not (kept and shown == kept['status']):
        links['problems'].append(problem)
    for item in links['new']:
        data['tasks'].append(new_task(item['key'], item['summary'], item['type'], TaskSource.MANUAL, item['owner'],
                                      status=item['status']))
        print(f"NEW {item['key']} {item['type']} owner={item['owner']} summary={item['summary']}")
    for key, change in links['changed'].items():
        find_task(data, key).update(change)
        print(f"CHANGED {key} " + ' '.join(f'{k}={v}' for k, v in change.items()))
    for key, seen in links['seen'].items():
        find_task(data, key)['board'] = {'seen': seen}
    for key in links['late']:
        print(f'LATE {key} was added after auto-merge was armed: it needs a follow-up Story')
    for line in links['problems']:
        print(line)
    data['sync_due'] = bool(links['problems'])
    data['links'] = {'at': now(), 'ok': not links['problems'], 'taken': {**links['taken'], **taken_by_person(data)}}
    add_to_history(data, 'sync', new=[i['key'] for i in links['new']], problems=links['problems'])
    return links


def follow_open_human_tasks(cfg, data):
    """After the merge the Story waits for the tasks of persons: name those that are open, or end the stop."""
    if (data.get('blocked') or {}).get('reason') != StopReason.AFTER_MERGE:
        return
    waiting_for = [t['key'] for t in open_human(data)]
    if waiting_for:
        data['blocked']['note'] = 'after the merge: ' + ', '.join(waiting_for)
        print(f"HUMAN_OPEN {','.join(waiting_for)}")
        return
    end_stop(cfg, data)
    add_to_history(data, 'resume', reason=StopReason.AFTER_MERGE, note="no person's task is open")
    print(f"RESUMED {data['story']} reason=AFTER_MERGE")


def do_sync(cfg, args, data):
    if not board_on(cfg):
        return 'SYNC_SKIPPED the board is off', 0
    if stopped_on_board(data):
        end_refinement(cfg, data)
    with writing_first(cfg, data), reading(args.story):
        linked, shown = read_subtasks_and_status(cfg, data)
    links = take_over_board(cfg, data, linked, shown)
    follow_open_human_tasks(cfg, data)
    if links['problems']:
        return f"SYNC_PROBLEMS {len(links['problems'])}", 10
    return f"SYNCED tasks={len(data['tasks'])} new={len(links['new'])}", 0


def do_planned(cfg, args, data):
    if not data['tasks']:
        sys.exit(f'REFUSED {args.story} has no tasks yet')
    if board_on(cfg) and data.get('sync_due', True):
        sys.exit('REFUSED run devloop story sync first: every task has to be a subtask')
    data['planned'] = True
    add_to_history(data, 'planned')
    return f"PLANNED {args.story} tasks={len(data['tasks'])}", 0


def do_drop_task(cfg, args, data):
    task = find_task(data, args.task)
    is_done = task['status'] == TaskStatus.DONE
    if is_done:
        task['detached'] = args.note
    else:
        data['tasks'].remove(task)   # commits it left behind are unreviewed: the gate names them
    data['sync_due'] = True
    add_to_history(data, 'drop-task', task=args.task, note=args.note, status=task['status'], head=task.get('head'))
    return f'DROPPED {args.task}' + (' (done: it stays in the record)' if is_done else ''), 0


def refuse_status(cfg, args, data, task):
    """Exits when the task cannot get this status now, or not with these options."""
    if is_human(task) and board_on(cfg):
        sys.exit(f"REFUSED {args.task} is a person's task: it follows the board, run devloop story sync\n"
                 'hint: hand nothing of it on. What the team has committed for it counts as unreviewed: the gate '
                 'names it (unreviewed_changes)')
    if is_human(task) and args.status not in (TaskStatus.TODO, TaskStatus.DONE):
        sys.exit(f"REFUSED {args.task} is a person's task: only todo or done")
    if not is_human(task) and args.status in (TaskStatus.IMPLEMENTING, TaskStatus.FIXING) and data.get('blocked'):
        sys.exit(f"REFUSED {args.story} is blocked ({data['blocked']['reason']}): see devloop story next")
    if args.lane and (is_human(task) or task['status'] != TaskStatus.TODO or args.status != TaskStatus.IMPLEMENTING):
        sys.exit('REFUSED --lane goes with --status implementing of an AI task that has not started')
    if args.status == TaskStatus.IMPLEMENTING and not is_human(task) and not (args.lane or task.get('lane')):
        sys.exit(f'REFUSED {args.task} has no lane yet: add --lane normal or --lane hard')
    if args.status == TaskStatus.REVIEW and not is_human(task) \
            and not ((args.base or task.get('base')) and (args.head or task.get('head'))):
        sys.exit('REFUSED review needs --base and --head: what the reviewer and the filter look at')
    if (args.base or args.head) and args.status != TaskStatus.REVIEW:
        sys.exit('REFUSED --base and --head go with --status review: the review starts again on them')


def refuse_without_reviews(args, task):
    """The filter needs the review of the task's present commit, and `done` needs both."""
    if is_human(task):
        return
    span = f"{(task.get('base') or '?')[:12]}..{(task.get('head') or '?')[:12]}"
    if args.status == TaskStatus.FILTER and not on_task_commit(task, ReviewStage.REVIEW):
        sys.exit(f'REFUSED the filter reads the review report: no review recorded on {span}')
    if args.status != TaskStatus.DONE:
        return
    missing = [] if on_task_commit(task, ReviewStage.REVIEW) else ['review']
    if not on_task_commit(task, ReviewStage.FILTER) \
            or task['reviews'][ReviewStage.FILTER].get('verdict') != Verdict.PASS:
        missing.append('filter PASS')
    if missing:
        sys.exit(f"REFUSED {args.task} cannot be done: {', '.join(missing)} missing on {span}\n"
                 'hint: the review and then the filter, both on the same base and head; '
                 'the filter must pass')


def do_task(cfg, args, data):
    task = find_task(data, args.task)
    refuse_status(cfg, args, data, task)
    refuse_without_reviews(args, task)
    if args.lane:
        task['lane'] = args.lane
    said = [task['reviews'][stage]['verdict'] for stage in (ReviewStage.FILTER, ReviewStage.REVIEW)
            if on_task_commit(task, stage)]
    if args.status == TaskStatus.FIXING or args.status == TaskStatus.IMPLEMENTING and (
            task['rounds'] or said[:1] == [Verdict.FAIL]):
        if limit_check(cfg, data, 'task_review_rounds', task['rounds'] + 1):
            return stop_at_limit(data, f"{args.task} was sent back {task['rounds']} times and is still "
                                       'not through the review.'), 4
        task['rounds'] += 1
    task['status'] = args.status
    if args.head:
        task['head'] = args.head
    if args.base:
        task['base'] = args.base
    if args.status == TaskStatus.DONE:
        data['sync_due'] = True
        if data.get('pr') and not is_human(task):
            data['pr_head'] = task['head']   # earlier verify and final results no longer count
    role = None if is_human(task) or args.status == TaskStatus.DONE else acting(cfg, task, STATUS_JOB[args.status])
    add_to_history(data, 'task', task=args.task, status=args.status, head=args.head, owner=task['owner'],
                   **({'role': role} if args.status in STEPS else {}))
    line = f"TASK {args.task} status={args.status} rounds={task['rounds']}" + (f' to={role}' if role else '')
    if args.status == TaskStatus.DONE and not is_human(task):
        line += f"\nCOMMIT https://github.com/{cfg['repo']}/commit/{task['head']}"
    return line, 0


def do_review(cfg, args, data):
    task = find_task(data, args.task)
    if task.get('head') and args.head != task['head']:
        sys.exit(f"STALE review for {args.task}: head {args.head[:12]} != task head {task['head'][:12]}")
    by = acting(cfg, task, Job.REVIEWER if args.stage == ReviewStage.REVIEW else Job.FILTER)
    task['reviews'][args.stage] = {'verdict': args.verdict, 'base': task.get('base'), 'head': args.head,
                                   'report': args.report, 'by': by, 'at': now()}
    add_to_history(data, 'review', task=args.task, stage=args.stage, verdict=args.verdict, head=args.head, by=by)
    return f'REVIEW {args.task} {args.stage}={args.verdict}', 0
