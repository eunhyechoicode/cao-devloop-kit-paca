#!/usr/bin/env python3
"""Record a reviewer's verdict on GitHub as the kit's App, and keep the report in the kit.

  devloop verdict task  --stage review|filter --story KEY --task KEY --head SHA --verdict PASS|FAIL --report FILE
      -> commit status devloop/review or devloop/review-filter on the task's last commit (the filter
         has the last word: it keeps the review's blockers that hold)
  devloop verdict pr    --story KEY --pr N --head SHA --verdict PASS|FAIL|ENV_FAIL --report FILE
      -> check run codex/build-test on the pull request head (hard-lane reviewer). ENV_FAIL means the
         machine could not build or test (no disk, no network, a missing tool) and says nothing
         about the code: the report is kept and no check is posted
  devloop verdict final --story KEY --pr N --head SHA --verdict APPROVE|REQUEST_CHANGES --report FILE
      -> pull request review by the App + check run fable/final-review (conductor's acceptance review)

The report is leak-checked, copied to state/reports/<STORY>/ and its path printed as
`REPORT <path>`. For `pr` and `final` the head must still be the pull request's head, or
nothing is posted (`STALE`, exit 2): a verdict is only ever attached to the commit it judged.
The last line is the reply to send to the conductor.
"""
import argparse
import os
import shutil
import subprocess
import sys
import time

from shared.settings import load
from shared.kit_folder import KIT_FOLDER
from shared.story.flow import acting
from shared.story.status import ReviewStage, Verdict
from shared.team.roles import Job, TeamRole
from commands.leak_check import scan_text


def gh_app(*args):
    res = subprocess.run([sys.executable, os.path.join(KIT_FOLDER, 'bin', 'devloop'), 'gh_app', *args],
                         capture_output=True, text=True)
    if res.returncode != 0:
        sys.exit((res.stdout + res.stderr).strip() or f'devloop gh_app {args[0]} failed')
    return res.stdout.strip()       # without a warning of the starter


def keep_report(cfg, story, name, src):
    with open(src, encoding='utf-8') as fh:
        text = fh.read()
    if not text.strip():
        sys.exit('REFUSED empty report')
    hits = scan_text(text)
    if hits:
        sys.exit(f"REFUSED leak_check: {', '.join(sorted({k for k, _ in hits}))} in {src}\n"
                 'hint: remove local paths, addresses, tokens and e-mail addresses from the report')
    folder = os.path.join(cfg['state_dir'], 'reports', story)
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, name)
    if os.path.abspath(src) != os.path.abspath(dest):
        shutil.copyfile(src, dest)
    print(f'REPORT {dest}')
    return dest, text


def summary_line(text, limit=110):
    for line in text.splitlines():
        line = line.strip().lstrip('#').strip()
        if line and not line.lower().startswith(('verdict', 'review ', 'task ')):
            return line[:limit]
    return ''


def name_of(cfg, role):
    spec = cfg['team'][role]
    return ' '.join(x for x in (spec['label'], spec.get('effort')) if x)


def task_actor(cfg, story, task_key, stage):
    """The role the Story's record names for this stage of the task: its lane decides."""
    from commands.story import read_story
    task = next((t for t in read_story(cfg, story)['tasks'] if t['key'] == task_key), None)
    if not task:
        sys.exit(f'NO_TASK {task_key} in {story}')
    return acting(cfg, task, Job.REVIEWER if stage == ReviewStage.REVIEW else Job.FILTER)


def pr_head(pr):
    import json
    return json.loads(gh_app('get', f'pulls/{pr}'))['head']['sha']


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    t = sub.add_parser('task')
    t.add_argument('--stage', required=True, choices=[stage.value for stage in ReviewStage])
    t.add_argument('--task', required=True)
    for p in (t, sub.add_parser('pr'), sub.add_parser('final')):
        p.add_argument('--story', required=True)
        p.add_argument('--head', required=True)
        p.add_argument('--report', required=True)
        if p is not t:
            p.add_argument('--pr', required=True, type=int)
    t.add_argument('--verdict', required=True, choices=[
        verdict.value for verdict in Verdict if verdict != Verdict.ENV_FAIL])
    sub.choices['pr'].add_argument('--verdict', required=True, choices=[verdict.value for verdict in Verdict])
    sub.choices['final'].add_argument('--verdict', required=True, choices=['APPROVE', 'REQUEST_CHANGES'])
    args = ap.parse_args()
    cfg = load()
    checks = cfg.get('checks', {})
    head = args.head.strip()
    if len(head) != 40:
        sys.exit('REFUSED --head must be the full 40-character commit sha')
    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())

    if args.cmd == 'task':
        path, text = keep_report(cfg, args.story, f'{args.task}-{args.stage}-{head[:8]}-{stamp}.md', args.report)
        ctx = checks['task_review' if args.stage == ReviewStage.REVIEW else 'task_filter']
        who = name_of(cfg, task_actor(cfg, args.story, args.task, args.stage))
        desc = f"{args.verdict} by {who} ({args.task}): {summary_line(text)}"
        print(gh_app('status', '--sha', head, '--context', ctx,
                     '--state', 'success' if args.verdict == Verdict.PASS else 'failure', '--description', desc))
        print(f"{args.stage.upper()} {args.task} {args.verdict} head={head} report={path}")
        return

    current = pr_head(args.pr)
    if current != head:
        print(f'STALE pr={args.pr} head={head[:12]} current={current[:12]}: nothing posted')
        sys.exit(2)
    if args.cmd == 'pr':
        path, _ = keep_report(cfg, args.story, f'pr{args.pr}-verify-{head[:8]}-{stamp}.md', args.report)
        label = name_of(cfg, TeamRole.REVIEWER_HARD)
        if args.verdict == Verdict.ENV_FAIL:
            print(f'VERIFY pr={args.pr} ENV_FAIL head={head} report={path}')
            return
        print(gh_app('check', '--sha', head, '--name', checks['codex'],
                     '--conclusion', 'success' if args.verdict == Verdict.PASS else 'failure',
                     '--title', f'{args.verdict}: build and tests by {label}', '--summary-file', path))
        print(f'VERIFY pr={args.pr} {args.verdict} head={head} report={path}')
        return

    path, _ = keep_report(cfg, args.story, f'pr{args.pr}-final-{head[:8]}-{stamp}.md', args.report)
    label = cfg['team'][TeamRole.CONDUCTOR]['label']
    print(gh_app('review', '--pr', str(args.pr), '--event', args.verdict, '--body-file', path, '--commit', head))
    print(gh_app('check', '--sha', head, '--name', checks['final'],
                 '--conclusion', 'success' if args.verdict == 'APPROVE' else 'failure',
                 '--title', f'{args.verdict}: acceptance review by {label}', '--summary-file', path))
    print(f'FINAL pr={args.pr} {args.verdict} head={head} report={path}')
