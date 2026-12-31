"""Makes the Analyst's folder: the project settings of Claude Code and the MCP server of the search at its top, and the
clone below them. So the cleaning of the clone does not reach the settings, and a .claude/ of the repository is not that
of the session. It also has semble load its models, as the search itself may not."""
import json
import sys
from pathlib import Path

from commands.analyst_folder.clone_mark import clone_in, write_mark
from commands.analyst_folder.project_settings import analyst_clone_command, mcp_servers, project_settings
from commands.analyst_folder.run_git import GitFailed, run_git
from commands.analyst_folder.run_semble import SembleFailed, run_semble


def make_folder(repository, folder):
    folder = Path(folder).resolve()
    if folder.exists() and not (folder.is_dir() and not any(folder.iterdir())):
        sys.exit(f'REFUSED {folder} exists and is not an empty folder')
    for argument in analyst_clone_command('search', folder):
        if '${' in argument:
            sys.exit(f'REFUSED {argument} has `${{` in it: in .mcp.json Claude Code would put a variable there')
    clone = clone_in(folder)
    try:
        run_git('clone', '--no-tags', '--origin', 'origin', '--', repository, str(clone))
    except GitFailed as exc:
        sys.exit(f'FAILED {exc}')
    (folder / '.claude').mkdir()
    for file, content in ((folder / '.claude' / 'settings.json', project_settings(folder)),
                          (folder / '.mcp.json', mcp_servers(folder))):
        file.write_text(json.dumps(content, indent=2) + '\n')
    failure = None
    try:
        run_semble('load the model', clone, 1, offline=False)       # any search loads what is missing
    except SembleFailed as exc:
        failure = exc
    except (KeyError, OSError):     # no account for this user, or no place for a temporary folder
        failure = 'semble could not be run on this machine'
    if failure:
        print(f"NOT LOADED the model of semble, as {failure}: the Analyst's search does not work before semble does",
              file=sys.stderr)
    write_mark(clone)       # last: a folder that is not complete has none
    print(f'MADE {folder}')
