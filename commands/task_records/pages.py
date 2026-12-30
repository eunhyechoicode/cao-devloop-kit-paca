"""Makes the pages of the task records from facts, without reading or writing a file. Library only."""
import re

from commands.task_records.review_reports import findings, task_rounds
from shared.paca.links import board_links, task_link
from shared.story.record_questions import is_human
from shared.story.status import PullRequestStage, ReviewStage, TaskSource, Verdict
from shared.story.task_status import acting
from shared.team.roles import OLD_NAMES, Job

START = '<!-- what-changed:start -->'
END = '<!-- what-changed:end -->'
PLACEHOLDER = '_To be written by the developer: what changed and why, in a few lines._'
STAGES = ((ReviewStage.REVIEW, 'Review'), (ReviewStage.FILTER, 'Filter'))


def filter_passed(verdicts):
    """A commit's reviews let the task go on: the filter passed it."""
    return verdicts.get(ReviewStage.FILTER) == Verdict.PASS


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
