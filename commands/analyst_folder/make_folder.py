"""Makes the Analyst's folder: the project settings of Claude Code at its top, and the clone below them. So the cleaning
of the clone does not reach the settings, and a .claude/ of the repository is not that of the session."""
import json
import sys
from pathlib import Path

from commands.analyst_folder.clone_mark import clone_in, write_mark
from commands.analyst_folder.project_settings import project_settings
from commands.analyst_folder.run_git import GitFailed, run_git


def make_folder(repository, folder):
    folder = Path(folder).resolve()
    if folder.exists() and not (folder.is_dir() and not any(folder.iterdir())):
        sys.exit(f'REFUSED {folder} exists and is not an empty folder')
    clone = clone_in(folder)
    try:
        run_git('clone', '--no-tags', '--origin', 'origin', '--', repository, str(clone))
    except GitFailed as exc:
        sys.exit(f'FAILED {exc}')
    (folder / '.claude').mkdir()
    (folder / '.claude' / 'settings.json').write_text(json.dumps(project_settings(folder), indent=2) + '\n')
    write_mark(clone)       # last: a folder that is not complete has none
    print(f'MADE {folder}')
