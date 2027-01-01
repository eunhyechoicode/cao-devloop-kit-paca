"""The text of the Result Summary, the final report of a Story, without any I/O. Library only."""
from shared.story.record_questions import is_human, open_human
from shared.story.status import PullRequestStage, Verdict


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
    """Result Summary: what the person who handed over the Story gets back on the board. A list, as Paca's MCP server and
    GitHub read it as Markdown, in which lines that follow each other are one paragraph."""
    merged = data['merged']
    verified = next((pr_result['head'] for pr_result in reversed(data.get('pr_results', []))
                     if pr_result['stage'] == PullRequestStage.VERIFY and pr_result['verdict'] == Verdict.PASS), None)
    lines = [f"Pull request: https://github.com/{cfg['repo']}/pull/{data['pr']} (merged)",
             f"Verified commit: {verified or 'none recorded'}"]
    if verified != merged.get('head'):
        lines.append(f"Merged commit: {merged.get('head')} (not the verified one)")
    lines.append(f'Tests: {tests}')
    lines.append('Work items: ' + ', '.join(
        f"{t['key']} {t['summary']}" + (' (by a person)' if is_human(t) else '') for t in data['tasks']))
    lines.append('Left to check: ' + (', '.join(t['key'] for t in open_human(data)) or 'nothing'))
    return '\n'.join([data['summary'], '', *(f'- {line}' for line in lines)]) + '\n'
