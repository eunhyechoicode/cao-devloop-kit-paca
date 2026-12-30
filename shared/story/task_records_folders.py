"""Where the task records of the Stories stand in the repository. Without any I/O. Library only."""
import re


def folder_of_all_task_records(cfg):
    return ((cfg.get('doc_tasks') or {}).get('dir') or 'doc-tasks').strip('/')


def story_folder_name(story):
    branch = story.get('branch') or ''
    if branch.startswith('story/') and len(branch) > len('story/'):
        return branch[len('story/'):]
    slug = re.sub(r'[^a-z0-9]+', '-', (story.get('summary') or '').lower()).strip('-')[:40]
    return f"{story['story']}-{slug}" if slug else story['story']
