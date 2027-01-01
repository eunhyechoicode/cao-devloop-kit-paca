"""The commands of devloop story that only look at a record and print what they find: show, next, human, stats and list.
Library only."""
import json
import os

from commands.story_commands.finished_stories import compare_finished_stories, finished_stories
from commands.story_commands.story_table import build_story_table, story_values
from shared.story.next_step import next_step
from shared.story.record_questions import is_human
from shared.story.records import read_record, records_dir
from shared.story.status import TaskStatus
from shared.story.timing import STEPS, timing


def do_show(cfg, args):
    print(json.dumps(read_record(cfg, args.story), indent=2, ensure_ascii=False))


def do_next(cfg, args):
    print(' '.join(x for x in next_step(cfg, read_record(cfg, args.story)) if x))


def do_human(cfg, args):
    rows = [t for t in read_record(cfg, args.story)['tasks'] if is_human(t)]
    for t in rows:
        when = 'after-merge' if t.get('after_merge') else 'before-merge'
        print(f"HUMAN {t['key']} {when} status={t['status']} summary={t['summary']}")
    if not rows:
        print('NO_HUMAN_TASKS')


def do_stats(cfg, args):
    if args.all and args.json:
        print(json.dumps([story_values(cfg, data) for data in finished_stories(cfg)], indent=2, ensure_ascii=False))
        return
    if args.all:
        print(compare_finished_stories(cfg))
        return
    data = read_record(cfg, args.story)
    if args.json:
        print(json.dumps(story_values(cfg, data), indent=2, ensure_ascii=False))
        return
    minutes, rows = timing(data)
    steps = lambda row: ' '.join(f'{step}={row[step]:.1f}' for step in STEPS)
    print(f"STATS {data['story']} minutes={minutes:.1f} reviews_failed={sum(len(r['failed']) for r in rows)}")
    for r in rows:
        print(f"{r['key']} {steps(r)} failed={','.join(r['failed']) or '-'} summary={r['summary']}")
    print(f"TOTAL {steps({step: sum(r[step] for r in rows) for step in STEPS})}")
    print(build_story_table(cfg, story_values(cfg, data)))


def do_list(cfg, args):
    for name in sorted(os.listdir(records_dir(cfg))):
        if name.endswith('.json'):
            data = read_record(cfg, name[:-5])
            done = sum(1 for t in data['tasks'] if t['status'] == TaskStatus.DONE)
            stopped = f" blocked={data['blocked']['reason']}" if data.get('blocked') else ''
            print(f"{data['story']} state={data['state']} tasks={done}/{len(data['tasks'])} pr={data.get('pr')} "
                  f"branch={data['branch']}{stopped}")
