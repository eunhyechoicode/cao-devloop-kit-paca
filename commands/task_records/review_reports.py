"""Reads the review reports of a Story, and the findings in them. Library only."""
import os
import re

FINDING = re.compile(r'^\s*-\s*\[(\w+)\]\s*(.+)$')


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
