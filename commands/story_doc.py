#!/usr/bin/env python3
"""Task records in the repository: one folder per Story, written by the developer just after
the Story's pull request opens, from the conductor's Story record and the review reports.

  devloop story_doc write --story KEY --pr N --into DIR   write or refresh the Story's folder and the index
  devloop story_doc check --story KEY --into DIR          exit 0 when every "What changed" is written,
                                                          every page exists, nothing leaks and no stopped
                                                          write has left a file

Settings (workplace.toml `doc_tasks`): `enabled`, `dir` (default `doc-tasks`), `board_links` (default
false; true links the Story and its tasks to Paca, which puts Paca's address into the repository).

Layout, inside the repository at DIR:

  doc-tasks/
    README.md                           the index: one row per Story
    KAN-35-refund-and-points-summary/   <STORY>-<slug>, the Story branch without `story/`
      README.md                         the Story: pull request, why, acceptance criteria,
                                        work items, everything the reviews found
      KAN-36.md                         one page per Task or Bug: what changed, review history,
      KAN-37.md                         and every review report in full (a person's task
                                        gets a short page that points to the board)

Writing again is safe and expected: a Bug found while the pull request is open changes the
record, and the gate holds until the pages cover every work item.

Everything except "What changed" comes from state/ (keys, commits, verdicts, rounds, findings,
reports), so the pages are facts, not a model's retelling. "What changed" is written by the
developer between the two markers below and is kept when the folder is written again.

Exit codes: 0 ok, 1 check failed, 2 a page would leak (nothing written for that page).
"""
import argparse
import os
import re
import sys

from shared.leaks import scan_text
from shared.paca.links import board_links, for_github, task_link
from shared.settings import load
from shared.story.record_questions import is_human
from shared.story.records import read_record
from shared.story.status import PullRequestStage, ReviewStage, TaskSource, Verdict
from shared.story.task_records_folders import folder_of_all_task_records, story_folder_name
from shared.story.task_status import acting
from shared.team.roles import OLD_NAMES, Job
from shared.write_file import write_in_one_step

START = '<!-- what-changed:start -->'
END = '<!-- what-changed:end -->'
PLACEHOLDER = '_To be written by the developer: what changed and why, in a few lines._'
STAGES = ((ReviewStage.REVIEW, 'Review'), (ReviewStage.FILTER, 'Filter'))


def filter_passed(verdicts):
    """A commit's reviews let the task go on: the filter passed it."""
    return verdicts.get(ReviewStage.FILTER) == Verdict.PASS
FINDING = re.compile(r'^\s*-\s*\[(\w+)\]\s*(.+)$')


# ---------------------------------------------------------------- facts from the record

def task_rounds(story, task_key):
    """[(head, {stage: verdict})] in the order the heads were first reviewed."""
    rounds, index = [], {}
    for ev in story.get('history', []):
        if ev.get('event') != 'review' or ev.get('task') != task_key or not ev.get('head'):
            continue
        head = ev['head']
        if head not in index:
            index[head] = len(rounds)
            rounds.append((head, {}))
        rounds[index[head]][1][ev['stage']] = ev['verdict']
    return rounds


def report_path(cfg, story_key, name_prefix, head):
    """The newest report commands/verdict.py kept for this task/stage (or PR stage) and head."""
    folder = os.path.join(cfg['state_dir'], 'reports', story_key)
    if not os.path.isdir(folder):
        return None
    prefix = f'{name_prefix}-{head[:8]}-'
    names = sorted(n for n in os.listdir(folder) if n.startswith(prefix) and n.endswith('.md'))
    return os.path.join(folder, names[-1]) if names else None


def file_text_or_empty(path):
    if not path or not os.path.exists(path):
        return ''
    with open(path, encoding='utf-8', errors='replace') as fh:
        return fh.read()


def read_reports(cfg, story):
    """{(name prefix, head): text} of the reports that the pages show, '' for one that was not kept."""
    names = [(f"{task['key']}-{stage}", head) for task in story.get('tasks', [])
             for head, verdicts in task_rounds(story, task['key']) for stage in verdicts]
    names += [(f"pr{story.get('pr')}-{pr_result.get('stage')}", pr_result.get('head') or '')
              for pr_result in story.get('pr_results', [])]
    return {(prefix, head): file_text_or_empty(report_path(cfg, story['story'], prefix, head))
            for prefix, head in names}


def read_story_pages(root):
    """[(folder name, text of its README.md)] in the order of the index."""
    return [(name, file_text_or_empty(os.path.join(root, name, 'README.md')))
            for name in sorted(os.listdir(root), key=story_sort_key)]


def findings(text):
    """`- [severity] text` lines under a "Findings" heading. A re-review's "Earlier findings"
    (what it confirmed fixed) are not new findings. A report without any Findings heading is
    read whole."""
    out, has_heading, inside = [], False, False
    for line in text.splitlines():
        h = re.match(r'^#{1,6}\s+(.*)$', line)
        if h:
            inside = h.group(1).strip().lower().startswith('findings')
            has_heading = has_heading or inside
            continue
        m = FINDING.match(line)
        if m and inside:
            out.append((m.group(1).lower(), m.group(2).strip()))
    if not has_heading:
        out = [(m.group(1).lower(), m.group(2).strip()) for m in map(FINDING.match, text.splitlines()) if m]
    return out


def problem_part(finding):
    """The finding without its suggested fix ("problem — fix"), shortened for a table cell."""
    parts = finding.split(' — ')
    head = ' — '.join(parts[:2]) if len(parts) >= 3 else finding
    head = head.replace('|', '\\|').strip()
    return head if len(head) <= 300 else head[:297].rstrip() + '...'


def lower_headings(text, by=2):
    """Push every Markdown heading `by` levels down, outside code fences."""
    out, fence = [], False
    for line in text.splitlines():
        if line.lstrip().startswith('```'):
            fence = not fence
        if not fence and re.match(r'^#{1,6} ', line):
            line = '#' * by + line
        out.append(line)
    return '\n'.join(out).strip('\n')


# ---------------------------------------------------------------- links

def gh_url(cfg, path):
    return f"https://github.com/{cfg['repo']}/{path}"


def commit_link(cfg, sha):
    return f"[`{sha[:7]}`]({gh_url(cfg, 'commit/' + sha)})" if sha else '—'


def pr_link(cfg, number):
    return f"[#{number}]({gh_url(cfg, f'pull/{number}')})" if number else '—'


def board_link(cfg, key):
    """The key as a link to Paca, or '' unless doc_tasks.board_links is true."""
    link = board_links(cfg) and task_link(cfg, key).replace('(', '%28').replace(')', '%29')
    return f'[{key}]({link})' if link else ''


def story_line(cfg, story, key):
    """The line under a task page's title: its Story, and the task on the board."""
    link = board_link(cfg, key)
    return f"Story: [{story['story']}](README.md)" + (f' · In Paca: {link}' if link else '')


def model_and_effort(cfg, role):
    """`GPT-6.3-Astra high`: the model and effort behind a role; '' for a role the team lacks."""
    spec = (cfg.get('team') or {}).get(OLD_NAMES.get(role, role))     # a record of an older kit has the old name
    return ' '.join(x for x in (spec.get('label') or spec.get('model'), spec.get('effort')) if x) if spec else ''


def team_line(cfg):
    return ' · '.join(f'{role}: {model_and_effort(cfg, role)}' for role in cfg.get('team') or {})


def escape_for_table_cell(text):
    return (text or '').replace('|', '\\|').replace('\n', ' ').strip()


# ---------------------------------------------------------------- pages

def sentence(text):
    """The text with a leading "Why:" dropped and its first letter in upper case."""
    text = re.sub(r'^\s*why\s*:\s*', '', (text or '').strip(), flags=re.I)
    return text[:1].upper() + text[1:]


def human_task_page(cfg, story, task):
    key = task['key']
    when = 'after the merge' if task.get('after_merge') else 'before the merge'
    lines = [
        f"<!-- devloop-doc story={story['story']} task={key} -->",
        f"# {key} · {task.get('summary', '')}",
        '',
        story_line(cfg, story, key),
        '',
        '| Item | Value |',
        '|---|---|',
        '| Done by | a person |',
        f'| When | {when} |',
        f"| Status when this page was written | {task.get('status')} |",
        '',
        'A person does this task; the AI team does not. Its outcome is recorded on the board.',
    ]
    return '\n'.join(lines).rstrip() + '\n'


def task_type_cell(task):
    return f"{task.get('type', 'Task')}{', added by a person' if task.get('source') == TaskSource.MANUAL else ''}"


def owner_cell(task):
    if not is_human(task):
        return f"AI, {task['lane']} lane" if task.get('lane') else 'AI'
    return 'person, after merge' if task.get('after_merge') else 'person'


def task_page(cfg, story, task, kept, reports):
    if is_human(task):
        return human_task_page(cfg, story, task)
    rounds = task_rounds(story, task['key'])
    lines = [
        *task_title(cfg, story, task),
        '',
        *task_items_table(cfg, task),
        '',
        *what_changed_section(kept),
        '',
        *review_history_section(cfg, rounds),
        '',
        *review_reports_section(task['key'], rounds, reports),
    ]
    return '\n'.join(lines).rstrip() + '\n'


def task_title(cfg, story, task):
    key = task['key']
    return [
        f"<!-- devloop-doc story={story['story']} task={key} -->",
        f"# {key} · {task.get('summary', '')}",
        '',
        story_line(cfg, story, key),
    ]


def task_items_table(cfg, task):
    head, base = task.get('head') or '', task.get('base') or ''
    commits = (f"[`{base[:7]}...{head[:7]}`]({gh_url(cfg, f'compare/{base}...{head}')})"
               if base and head else commit_link(cfg, head))
    seen = task.get('reviews') or {}
    labels = {stage: model_and_effort(cfg, seen.get(stage, {}).get('by')
                                      or acting(cfg, task, Job.REVIEWER if stage == ReviewStage.REVIEW else Job.FILTER))
              for stage, _ in STAGES}
    passed = filter_passed({s: seen[s].get('verdict') for s, _ in STAGES if seen.get(s, {}).get('head') == head})
    result = f"{task.get('status')}" + (f", the reviews passed on `{head[:7]}`" if passed and head else '')
    return [
        '| Item | Value |',
        '|---|---|',
        f'| Type | {task_type_cell(task)} |',
        f'| Result | {result} |',
        f"| Fix rounds | {task.get('rounds', 0)} |",
        f'| Commits | {commits} |',
        f"| Lane | {task.get('lane') or '—'} |",
        f"| Developer | {model_and_effort(cfg, acting(cfg, task, Job.DEVELOPER)) or '—'} |",
        f"| Review | {labels[ReviewStage.REVIEW] or '—'} |",
        f"| Filter | {labels[ReviewStage.FILTER] or '—'} |",
    ]


def what_changed_section(kept):
    return ['## What changed', '', START, kept or PLACEHOLDER, END]


def review_history_section(cfg, rounds):
    lines = ['## Review history', '']
    if not rounds:
        return lines + ['No review was recorded.']
    lines += ['| Round | Commit | Review | Filter |', '|---|---|---|---|']
    for i, (sha, verdicts) in enumerate(rounds, 1):
        lines.append(f"| {i} | {commit_link(cfg, sha)} | {verdicts.get(ReviewStage.REVIEW, '—')} | "
                     f"{verdicts.get(ReviewStage.FILTER, '—')} |")
    return lines


def review_reports_section(task_key, rounds, reports):
    lines = ['## Review reports', '']
    if not rounds:
        return lines + ['No reports.']
    for i, (sha, verdicts) in enumerate(rounds, 1):
        for stage, name in STAGES:
            if stage not in verdicts:
                continue
            text = reports[f'{task_key}-{stage}', sha]
            if not text:
                lines += [f'### Round {i} · {name} · {verdicts[stage]}', '', 'The report was not kept.', '']
                continue
            body = text.strip().splitlines()
            title = body[0].lstrip('#').strip() if body and body[0].startswith('#') else f'{name}: {task_key}'
            lines += [f'### Round {i} · {title}', '', lower_headings('\n'.join(body[1:])), '']
    return lines


def outcome_of_task_finding(stage, verdicts, later_pass):
    if verdicts.get(stage) == Verdict.PASS:
        return 'noted; did not block'
    if stage == ReviewStage.REVIEW and filter_passed(verdicts):
        return 'not kept by the filter; its report says why'
    return f'fixed; the reviews passed on `{later_pass[:7]}`' if later_pass else 'open'


def pull_request_step(pr_result):
    return 'Build and test' if pr_result.get('stage') == PullRequestStage.VERIFY else 'Acceptance review'


def story_findings(story, reports):
    """Rows for "Found in review": (where, review, severity, finding, outcome)."""
    rows = []
    for task in story.get('tasks', []):
        rounds = task_rounds(story, task['key'])
        for i, (sha, verdicts) in enumerate(rounds):
            later_pass = next((h for h, v in rounds[i + 1:] if filter_passed(v)), None)
            # A failed filter's list is what went to the developer, and it repeats the review's
            # blockers that held. Otherwise the review's own findings are what there is to tell.
            stage = ReviewStage.FILTER if verdicts.get(ReviewStage.FILTER) == Verdict.FAIL else ReviewStage.REVIEW
            text = reports[f"{task['key']}-{stage}", sha] if verdicts.get(stage) else ''
            for severity, finding in findings(text):
                rows.append((f"[{task['key']}]({task['key']}.md)", f'{dict(STAGES)[stage]} on `{sha[:7]}`',
                             severity, problem_part(finding), outcome_of_task_finding(stage, verdicts, later_pass)))
    for pr_result in story.get('pr_results', []):
        head = pr_result.get('head') or ''
        for severity, finding in findings(reports[f"pr{story.get('pr')}-{pr_result.get('stage')}", head]):
            outcome = {Verdict.PASS: 'noted; did not block',
                       Verdict.ENV_FAIL: 'the build machine failed; run again'}.get(
                pr_result.get('verdict'), 'sent back for a fix')
            rows.append(('pull request', f'{pull_request_step(pr_result)} on `{head[:7]}`', severity,
                         problem_part(finding), outcome))
    return rows


def story_page(cfg, story, pr_number, reports):
    lines = [
        *story_title(story, pr_number),
        '',
        *story_items_table(cfg, story, pr_number),
        '',
        *why_section(story),
        '',
        *acceptance_criteria_section(story),
        '',
        *work_items_section(cfg, story),
        '',
        *found_in_review_section(story, reports),
        '',
        *pull_request_section(cfg, story),
    ]
    return '\n'.join(lines).rstrip() + '\n'


def story_title(story, pr_number):
    return [
        f"<!-- devloop-doc story={story['story']} pr={pr_number or ''} tasks={len(story.get('tasks', []))} -->",
        f"# {story['story']} · {story.get('summary', '')}",
    ]


def story_items_table(cfg, story, pr_number):
    link = board_link(cfg, story['story'])
    return [
        '| Item | Value |',
        '|---|---|',
        *([f'| In Paca | {link} |'] if link else []),
        f'| Pull request | {pr_link(cfg, pr_number)} |',
        f"| Branch | `{story.get('branch', '')}` |",
        f"| Base commit | {commit_link(cfg, story.get('base_sha'))} |",
        f"| Started | {(story.get('created_at') or '').replace('T', ' ').replace('Z', ' UTC')} |",
        f"| Work items | {len(story.get('tasks', []))} |",
        f'| Team | {team_line(cfg)} |',
    ]


def why_section(story):
    return ['## Why', '', sentence(story.get('why')) or '_See the Story on the board._']


def acceptance_criteria_section(story):
    criteria = [f'- {c}' for c in story.get('criteria') or []]
    return ['## Acceptance criteria', '', *(criteria or ['_See the Story on the board._'])]


def work_items_section(cfg, story):
    lines = ['## Work items', '',
             '| Key | Type | Summary | Done by | Last commit | Fix rounds | Review | Filter |',
             '|---|---|---|---|---|---|---|---|']
    for task in story.get('tasks', []):
        reviews = task.get('reviews') or {}
        about_task = (f"| [{task['key']}]({task['key']}.md) | {task_type_cell(task)} | "
                      f"{escape_for_table_cell(task.get('summary'))} | {owner_cell(task)} |")
        if is_human(task):
            lines.append(f'{about_task} — | — | — | — |')
            continue
        lines.append(f"{about_task} {commit_link(cfg, task.get('head'))} | {task.get('rounds', 0)} | "
                     f"{reviews.get(ReviewStage.REVIEW, {}).get('verdict', '—')} | "
                     f"{reviews.get(ReviewStage.FILTER, {}).get('verdict', '—')} |")
    return lines


def found_in_review_section(story, reports):
    lines, rows = ['## Found in review', ''], story_findings(story, reports)
    if not rows:
        return lines + ['The reviews found nothing to report.']
    lines += ['| Where | Review | Severity | Finding | Outcome |', '|---|---|---|---|---|']
    return lines + [f'| {a} | {b} | {c} | {d} | {e} |' for a, b, c, d, e in rows]


def pull_request_section(cfg, story):
    lines, results = ['## Pull request', ''], story.get('pr_results') or []
    if not results:
        return lines + ['The build and test, the acceptance review and the merge happen on the pull request '
                        'after this page is written; their results are on the pull request and on the board.']
    lines += ['| Step | Commit | Result |', '|---|---|---|']
    for pr_result in results:
        lines.append(f"| {pull_request_step(pr_result)} | {commit_link(cfg, pr_result.get('head'))} | "
                     f"{pr_result.get('verdict')} |")
    return lines + ['', 'Anything after these results, and the merge, is on the pull request and on the board.']


MARK = re.compile(r'<!-- devloop-doc story=(\S+) pr=(\S*) tasks=(\d+) -->')


def story_sort_key(name):
    m = re.match(r'([A-Za-z]+)-(\d+)', name)
    return (m.group(1), int(m.group(2))) if m else (name, 0)


def index_page(cfg, story_pages):
    rows = []
    for name, text in story_pages:
        m = MARK.search(text)
        if not m:
            continue
        title = next((ln[2:] for ln in text.splitlines() if ln.startswith('# ')), m.group(1))
        summary = title.split(' · ', 1)[1] if ' · ' in title else ''
        pr = int(m.group(2)) if m.group(2).isdigit() else None
        rows.append(f'| [{m.group(1)}]({name}/README.md) | {escape_for_table_cell(summary)} | '
                    f'{m.group(3)} | {pr_link(cfg, pr)} |')
    lines = [
        '# Task records',
        '',
        'One folder per Story, added by the Story\'s own pull request. Each folder has the Story',
        'page (`README.md`) and one page per Task or Bug: what changed, every review round with its full',
        'report, and what the reviews found.',
        '',
        '| Story | Summary | Work items | Pull request |',
        '|---|---|---|---|',
    ] + rows
    return '\n'.join(lines).rstrip() + '\n'


# ---------------------------------------------------------------- write and check

def kept_text(path):
    text = file_text_or_empty(path)
    if START in text and END in text:
        inner = text.split(START, 1)[1].split(END, 1)[0].strip()
        if inner and inner != PLACEHOLDER:
            return inner
    return ''


def write_page(path, text):
    hits = scan_text(text)
    if hits:
        for kind, number in hits:
            print(f'HIT {kind} {path} line={number}')
        return False
    write_in_one_step(path, text)
    return True


def repo_root(into):
    into = os.path.abspath(os.path.expanduser(into))
    if not os.path.isdir(os.path.join(into, '.git')):
        sys.exit(f'NOT_A_REPO {into}\nhint: --into is the root of your clone (run it from there with --into .)')
    return into


def do_write(cfg, story, pr_number, into):
    root = os.path.join(repo_root(into), folder_of_all_task_records(cfg))
    folder = os.path.join(root, story_folder_name(story))
    os.makedirs(folder, exist_ok=True)
    reports = read_reports(cfg, story)
    ok, pending = True, []
    for task in story.get('tasks', []):
        path = os.path.join(folder, f"{task['key']}.md")
        kept = kept_text(path)
        if not kept and not is_human(task):
            pending.append(task['key'])
        ok &= write_page(path, for_github(cfg, task_page(cfg, story, task, kept, reports)))
    ok &= write_page(os.path.join(folder, 'README.md'), for_github(cfg, story_page(cfg, story, pr_number, reports)))
    ok &= write_page(os.path.join(root, 'README.md'), for_github(cfg, index_page(cfg, read_story_pages(root))))
    rel = os.path.relpath(folder, repo_root(into))
    print(f"WROTE {rel} pages={len(story.get('tasks', [])) + 1} index={folder_of_all_task_records(cfg)}/README.md")
    if pending:
        print(f"TODO what-changed: {', '.join(pending)} (write it between the markers, then run check)")
    return 0 if ok else 2


def do_check(cfg, story, into):
    root = os.path.join(repo_root(into), folder_of_all_task_records(cfg))
    folder = os.path.join(root, story_folder_name(story))
    problems = []
    for name in ['README.md'] + [f"{t['key']}.md" for t in story.get('tasks', [])]:
        if not os.path.exists(os.path.join(folder, name)):
            problems.append(f'MISSING {os.path.relpath(os.path.join(folder, name), repo_root(into))}')
    for task in story.get('tasks', []):
        path = os.path.join(folder, f"{task['key']}.md")
        if not is_human(task) and os.path.exists(path) and not kept_text(path):
            problems.append(f"MISSING what-changed {task['key']}")
    for path in [os.path.join(root, 'README.md')] + [os.path.join(place, name) for place, _, names in os.walk(folder)
                                                    for name in names]:
        for kind, number in scan_text(file_text_or_empty(path)):
            problems.append(f'HIT {kind} {os.path.relpath(path, repo_root(into))} line={number}')
    left = [os.path.join(place, name) for place, _, names in os.walk(root) for name in names if name.endswith('.tmp')]
    problems += [f'LEFT {os.path.relpath(path, repo_root(into))} by a write that was stopped: delete it'
                 for path in left]
    if problems:
        print('\n'.join(problems))
        return 1
    print(f'OK {os.path.relpath(folder, repo_root(into))}')
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    w = sub.add_parser('write')
    w.add_argument('--story', required=True)
    w.add_argument('--pr', type=int)
    w.add_argument('--into', default='.')
    c = sub.add_parser('check')
    c.add_argument('--story', required=True)
    c.add_argument('--into', default='.')
    args = ap.parse_args()
    cfg = load()
    story = read_record(cfg, args.story)
    if args.cmd == 'write':
        sys.exit(do_write(cfg, story, args.pr or story.get('pr'), args.into))
    sys.exit(do_check(cfg, story, args.into))
