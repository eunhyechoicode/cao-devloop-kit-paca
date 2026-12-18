#!/usr/bin/env python3
"""Task records in the repository: one folder per Story, written by the developer just after
the Story's pull request opens, from the conductor's Story record and the review reports.

  story_doc.py write --story KEY --pr N --into DIR   write or refresh the Story's folder and the index
  story_doc.py check --story KEY --into DIR          exit 0 when every "What changed" is written,
                                                     every page exists and nothing leaks

Settings (workplace.json `doc_tasks`): `enabled`, `dir` (default `doc-tasks`), `link_jira`
(default true; false writes Jira keys without links, e.g. for a public repository).

Layout, inside the repository at DIR:

  doc-tasks/
    README.md                           the index: one row per Story
    KAN-35-refund-and-points-summary/   <STORY>-<slug>, the Story branch without `story/`
      README.md                         the Story: Jira, pull request, why, acceptance criteria,
                                        work items, everything the reviews found
      KAN-36.md                         one page per Task or Bug: what changed, review history,
      KAN-37.md                         and every review report in full (a person's task
                                        gets a short page that points to Jira)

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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from workplace import load  # noqa: E402

START = '<!-- what-changed:start -->'
END = '<!-- what-changed:end -->'
PLACEHOLDER = '_To be written by the developer: what changed and why, in a few lines._'
STAGES = (('review1', 'Review 1'), ('review2', 'Review 2'), ('filter', 'Filter'))


def cleared(verdicts):
    """A commit's reviews let the task go on: the filter passed it (older records: both reviews)."""
    if 'filter' in verdicts:
        return verdicts['filter'] == 'PASS'
    return all(verdicts.get(s) == 'PASS' for s in ('review1', 'review2'))
FINDING = re.compile(r'^\s*-\s*\[(\w+)\]\s*(.+)$')


# ---------------------------------------------------------------- facts from the record

def doc_dir(cfg):
    return ((cfg.get('doc_tasks') or {}).get('dir') or 'doc-tasks').strip('/')


def folder_name(story):
    branch = story.get('branch') or ''
    if branch.startswith('story/') and len(branch) > len('story/'):
        return branch[len('story/'):]
    slug = re.sub(r'[^a-z0-9]+', '-', (story.get('summary') or '').lower()).strip('-')[:40]
    return f"{story['story']}-{slug}" if slug else story['story']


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
    """The newest report verdict.py kept for this task/stage (or PR stage) and head."""
    folder = os.path.join(cfg['state_dir'], 'reports', story_key)
    if not os.path.isdir(folder):
        return None
    prefix = f'{name_prefix}-{head[:8]}-'
    names = sorted(n for n in os.listdir(folder) if n.startswith(prefix) and n.endswith('.md'))
    return os.path.join(folder, names[-1]) if names else None


def read(path):
    if not path or not os.path.exists(path):
        return ''
    with open(path, encoding='utf-8', errors='replace') as fh:
        return fh.read()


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


def demote(text, by=2):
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

def jira_link(cfg, key):
    jira = cfg.get('jira') or {}
    site = (jira.get('site') or '').strip().rstrip('/')
    if not jira.get('enabled') or not site or (cfg.get('doc_tasks') or {}).get('link_jira') is False:
        return key
    if not site.startswith('http'):
        site = 'https://' + site
    return f'[{key}]({site}/browse/{key})'


def gh_url(cfg, path):
    return f"https://github.com/{cfg['repo']}/{path}"


def commit_link(cfg, sha):
    return f"[`{sha[:7]}`]({gh_url(cfg, 'commit/' + sha)})" if sha else '—'


def pr_link(cfg, number):
    return f"[#{number}]({gh_url(cfg, f'pull/{number}')})" if number else '—'


def team_line(cfg):
    team = cfg.get('team') or {}
    parts = []
    for role, label in (('conductor', 'conductor, final review'), ('developer', 'developer'),
                        ('task_reviewer', 'review 1 and the filter'), ('codex_reviewer', 'review 2, build and test')):
        if role in team:
            parts.append(f"{team[role].get('label', team[role].get('model', role))} ({label})")
    return ' · '.join(parts)


def cell(text):
    return (text or '').replace('|', '\\|').replace('\n', ' ').strip()


# ---------------------------------------------------------------- pages

def sentence(text):
    """The text with a leading "Why:" dropped and its first letter in upper case."""
    text = re.sub(r'^\s*why\s*:\s*', '', (text or '').strip(), flags=re.I)
    return text[:1].upper() + text[1:]


def is_human(task):
    return task.get('owner') == 'human'


def human_task_page(cfg, story, task):
    key = task['key']
    when = 'after the merge' if task.get('after_merge') else 'before the merge'
    lines = [
        f"<!-- devloop-doc story={story['story']} task={key} -->",
        f"# {key} · {task.get('summary', '')}",
        '',
        f"Story: [{story['story']}](README.md) · Jira: {jira_link(cfg, key)}",
        '',
        '| Item | Value |',
        '|---|---|',
        '| Done by | a person |',
        f'| When | {when} |',
        f"| Status when this page was written | {task.get('status')} |",
        '',
        'A person does this task in Jira; the AI team does not. Its outcome is recorded on the '
        'Jira issue.',
    ]
    return '\n'.join(lines).rstrip() + '\n'


def kind(task):
    return f"{task.get('type', 'Task')}{', added by a person' if task.get('source') == 'manual' else ''}"


def owner_cell(task):
    if not is_human(task):
        return 'AI'
    return 'person, after merge' if task.get('after_merge') else 'person'


def task_page(cfg, story, task, kept):
    key = task['key']
    if is_human(task):
        return human_task_page(cfg, story, task)
    rounds = task_rounds(story, key)
    labels = {s: (cfg.get('team') or {}).get(r, {}).get('label', '')
              for s, r in (('review1', 'task_reviewer'), ('review2', 'codex_reviewer'),
                           ('filter', 'task_reviewer'))}
    head, base = task.get('head') or '', task.get('base') or ''
    commits = (f"[`{base[:7]}...{head[:7]}`]({gh_url(cfg, f'compare/{base}...{head}')})"
               if base and head else commit_link(cfg, head))
    seen = task.get('reviews') or {}
    passed = cleared({s: seen[s].get('verdict') for s, _ in STAGES if seen.get(s, {}).get('head') == head})
    result = f"{task.get('status')}" + (f", the reviews passed on `{head[:7]}`" if passed and head else '')
    lines = [
        f"<!-- devloop-doc story={story['story']} task={key} -->",
        f"# {key} · {task.get('summary', '')}",
        '',
        f"Story: [{story['story']}](README.md) · Jira: {jira_link(cfg, key)}",
        '',
        '| Item | Value |',
        '|---|---|',
        f'| Type | {kind(task)} |',
        f'| Result | {result} |',
        f"| Fix rounds | {task.get('rounds', 0)} |",
        f'| Commits | {commits} |',
        f"| Review 1 | {labels['review1'] or '—'} |",
        f"| Review 2 | {labels['review2'] or '—'} |",
        f"| Filter | {labels['filter'] or '—'} |",
        '',
        '## What changed',
        '',
        START,
        kept or PLACEHOLDER,
        END,
        '',
        '## Review history',
        '',
    ]
    if rounds:
        lines += ['| Round | Commit | Review 1 | Review 2 | Filter |', '|---|---|---|---|---|']
        for i, (sha, verdicts) in enumerate(rounds, 1):
            lines.append(f"| {i} | {commit_link(cfg, sha)} | {verdicts.get('review1', '—')} | "
                         f"{verdicts.get('review2', '—')} | {verdicts.get('filter', '—')} |")
    else:
        lines.append('No review was recorded.')
    lines += ['', '## Review reports', '']
    for i, (sha, verdicts) in enumerate(rounds, 1):
        for stage, name in STAGES:
            if stage not in verdicts:
                continue
            text = read(report_path(cfg, story['story'], f'{key}-{stage}', sha))
            if not text:
                lines += [f'### Round {i} · {name} · {verdicts[stage]}', '', 'The report was not kept.', '']
                continue
            body = text.strip().splitlines()
            title = body[0].lstrip('#').strip() if body and body[0].startswith('#') else f'{name}: {key}'
            lines += [f'### Round {i} · {title}', '', demote('\n'.join(body[1:])), '']
    if not rounds:
        lines.append('No reports.')
    return '\n'.join(lines).rstrip() + '\n'


def story_findings(cfg, story):
    """Rows for "Found in review": (where, review, severity, finding, outcome)."""
    rows = []
    for task in story.get('tasks', []):
        rounds = task_rounds(story, task['key'])
        for i, (sha, verdicts) in enumerate(rounds):
            later_pass = next((h for h, v in rounds[i + 1:] if cleared(v)), None)
            dropped = verdicts.get('filter') == 'PASS'   # the filter let this commit go on
            for stage, name in STAGES:
                verdict = verdicts.get(stage)
                if not verdict:
                    continue
                text = read(report_path(cfg, story['story'], f"{task['key']}-{stage}", sha))
                for severity, finding in findings(text):
                    if verdict == 'FAIL' and dropped and stage != 'filter':
                        outcome = 'not kept by the filter; its report says why'
                    elif verdict == 'FAIL':
                        outcome = f'fixed; the reviews passed on `{later_pass[:7]}`' if later_pass else 'open'
                    else:
                        outcome = 'noted; did not block'
                    rows.append((f"[{task['key']}]({task['key']}.md)", f'{name} on `{sha[:7]}`',
                                 severity, problem_part(finding), outcome))
    number = story.get('pr')
    for res in story.get('pr_results', []):
        stage = res.get('stage')
        name = 'Codex build and test' if stage == 'verify' else 'Final review'
        text = read(report_path(cfg, story['story'], f'pr{number}-{stage}', res.get('head') or ''))
        for severity, finding in findings(text):
            outcome = {'PASS': 'noted; did not block', 'ENV_FAIL': 'the build machine failed; run again'}.get(
                res.get('verdict'), 'sent back for a fix')
            rows.append(('pull request', f"{name} on `{(res.get('head') or '')[:7]}`", severity,
                         problem_part(finding), outcome))
    return rows


def story_page(cfg, story, pr_number):
    tasks = story.get('tasks', [])
    lines = [
        f"<!-- devloop-doc story={story['story']} pr={pr_number or ''} tasks={len(tasks)} -->",
        f"# {story['story']} · {story.get('summary', '')}",
        '',
        '| Item | Value |',
        '|---|---|',
        f"| Jira | {jira_link(cfg, story['story'])} |",
        f'| Pull request | {pr_link(cfg, pr_number)} |',
        f"| Branch | `{story.get('branch', '')}` |",
        f"| Base commit | {commit_link(cfg, story.get('base_sha'))} |",
        f"| Started | {(story.get('created_at') or '').replace('T', ' ').replace('Z', ' UTC')} |",
        f'| Work items | {len(tasks)} |',
        f'| Team | {team_line(cfg)} |',
        '',
        '## Why',
        '',
        sentence(story.get('why')) or '_See the Jira Story._',
        '',
        '## Acceptance criteria',
        '',
    ]
    criteria = story.get('criteria') or []
    lines += [f'- {c}' for c in criteria] if criteria else ['_See the Jira Story._']
    lines += ['', '## Work items', '',
              '| Key | Type | Summary | Done by | Last commit | Fix rounds | Review 1 | Review 2 | Filter |',
              '|---|---|---|---|---|---|---|---|---|']
    for task in tasks:
        reviews = task.get('reviews') or {}
        if is_human(task):
            lines.append(f"| [{task['key']}]({task['key']}.md) | {kind(task)} | {cell(task.get('summary'))} | "
                         f"{owner_cell(task)} | — | — | — | — | — |")
            continue
        lines.append(f"| [{task['key']}]({task['key']}.md) | {kind(task)} | {cell(task.get('summary'))} | AI | "
                     f"{commit_link(cfg, task.get('head'))} | {task.get('rounds', 0)} | "
                     f"{reviews.get('review1', {}).get('verdict', '—')} | {reviews.get('review2', {}).get('verdict', '—')} | "
                     f"{reviews.get('filter', {}).get('verdict', '—')} |")
    lines += ['', '## Found in review', '']
    rows = story_findings(cfg, story)
    if rows:
        lines += ['| Where | Review | Severity | Finding | Outcome |', '|---|---|---|---|---|']
        lines += [f'| {a} | {b} | {c} | {d} | {e} |' for a, b, c, d, e in rows]
    else:
        lines.append('The reviews found nothing to report.')
    lines += ['', '## Pull request', '']
    results = story.get('pr_results') or []
    if results:
        lines += ['| Step | Commit | Result |', '|---|---|---|']
        for res in results:
            name = 'Codex build and test' if res.get('stage') == 'verify' else 'Final review'
            lines.append(f"| {name} | {commit_link(cfg, res.get('head'))} | {res.get('verdict')} |")
        lines += ['', 'Anything after these results, and the merge, is on the pull request and in Jira.']
    else:
        lines.append('The Codex build and test, the final review and the merge happen on the pull request '
                     'after this page is written; their results are on the pull request and in Jira.')
    return '\n'.join(lines).rstrip() + '\n'


MARK = re.compile(r'<!-- devloop-doc story=(\S+) pr=(\S*) tasks=(\d+) -->')


def story_sort_key(name):
    m = re.match(r'([A-Za-z]+)-(\d+)', name)
    return (m.group(1), int(m.group(2))) if m else (name, 0)


def index_page(cfg, root):
    rows = []
    for name in sorted(os.listdir(root), key=story_sort_key):
        text = read(os.path.join(root, name, 'README.md'))
        m = MARK.search(text)
        if not m:
            continue
        title = next((ln[2:] for ln in text.splitlines() if ln.startswith('# ')), m.group(1))
        summary = title.split(' · ', 1)[1] if ' · ' in title else ''
        pr = int(m.group(2)) if m.group(2).isdigit() else None
        rows.append(f'| [{m.group(1)}]({name}/README.md) | {cell(summary)} | {m.group(3)} | {pr_link(cfg, pr)} |')
    lines = [
        '# Task records',
        '',
        'One folder per Jira Story, added by the Story\'s own pull request. Each folder has the Story',
        'page (`README.md`) and one page per Task or Bug: what changed, every review round with its full',
        'report, and what the reviews found.',
        '',
        '| Story | Summary | Work items | Pull request |',
        '|---|---|---|---|',
    ] + rows
    return '\n'.join(lines).rstrip() + '\n'


# ---------------------------------------------------------------- write and check

def kept_text(path):
    text = read(path)
    if START in text and END in text:
        inner = text.split(START, 1)[1].split(END, 1)[0].strip()
        if inner and inner != PLACEHOLDER:
            return inner
    return ''


def leaks(text):
    from leak_check import scan_text
    return scan_text(text)


def write_page(path, text):
    hits = leaks(text)
    if hits:
        for kind, number in hits:
            print(f'HIT {kind} {path} line={number}')
        return False
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        fh.write(text)
    os.replace(tmp, path)
    return True


def repo_root(into):
    into = os.path.abspath(os.path.expanduser(into))
    if not os.path.isdir(os.path.join(into, '.git')):
        sys.exit(f'NOT_A_REPO {into}\nhint: --into is the root of your clone (run it from there with --into .)')
    return into


def do_write(cfg, story, pr_number, into):
    root = os.path.join(repo_root(into), doc_dir(cfg))
    folder = os.path.join(root, folder_name(story))
    os.makedirs(folder, exist_ok=True)
    ok, pending = True, []
    for task in story.get('tasks', []):
        path = os.path.join(folder, f"{task['key']}.md")
        kept = kept_text(path)
        if not kept and not is_human(task):
            pending.append(task['key'])
        ok &= write_page(path, task_page(cfg, story, task, kept))
    ok &= write_page(os.path.join(folder, 'README.md'), story_page(cfg, story, pr_number))
    ok &= write_page(os.path.join(root, 'README.md'), index_page(cfg, root))
    rel = os.path.relpath(folder, repo_root(into))
    print(f"WROTE {rel} pages={len(story.get('tasks', [])) + 1} index={doc_dir(cfg)}/README.md")
    if pending:
        print(f"TODO what-changed: {', '.join(pending)} (write it between the markers, then run check)")
    return 0 if ok else 2


def do_check(cfg, story, into):
    root = os.path.join(repo_root(into), doc_dir(cfg))
    folder = os.path.join(root, folder_name(story))
    problems = []
    for name in ['README.md'] + [f"{t['key']}.md" for t in story.get('tasks', [])]:
        if not os.path.exists(os.path.join(folder, name)):
            problems.append(f'MISSING {os.path.relpath(os.path.join(folder, name), repo_root(into))}')
    for task in story.get('tasks', []):
        path = os.path.join(folder, f"{task['key']}.md")
        if not is_human(task) and os.path.exists(path) and not kept_text(path):
            problems.append(f"MISSING what-changed {task['key']}")
    for path in [os.path.join(root, 'README.md')] + [os.path.join(folder, n) for n in
                                                    (os.listdir(folder) if os.path.isdir(folder) else [])]:
        for kind, number in leaks(read(path)):
            problems.append(f'HIT {kind} {os.path.relpath(path, repo_root(into))} line={number}')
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
    from story import read_story
    story = read_story(cfg, args.story)
    if args.cmd == 'write':
        sys.exit(do_write(cfg, story, args.pr or story.get('pr'), args.into))
    sys.exit(do_check(cfg, story, args.into))


if __name__ == '__main__':
    main()
