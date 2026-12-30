"""Saves the pages of a Story's task records, and checks the saved ones. Library only."""
import os
import sys

from commands.task_records.pages import END, PLACEHOLDER, START, index_page, story_page, story_sort_key, task_page
from commands.task_records.review_reports import file_text_or_empty, read_reports
from shared.leaks import scan_text
from shared.paca.links import for_github
from shared.story.record_questions import is_human
from shared.story.task_records_folders import folder_of_all_task_records, story_folder_name
from shared.write_file import write_in_one_step


def read_story_pages(root):
    """[(folder name, text of its README.md)] in the order of the index."""
    return [(name, file_text_or_empty(os.path.join(root, name, 'README.md')))
            for name in sorted(os.listdir(root), key=story_sort_key)]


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
