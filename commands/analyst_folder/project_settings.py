"""The project settings of Claude Code for the Analyst's folder: the hook that updates the clone, and what the Analyst
must not use or read. The names are those of Claude Code's documentation: hooks, permissions and tools reference."""
import shlex
import sys

from shared.connections import ANALYST_HOOK_TIMEOUT_SECONDS
from shared.kit_folder import KIT_FOLDER

DENIED_TOOLS = ('Bash', 'PowerShell', 'Monitor',                    # the shell
                'Edit', 'Write', 'NotebookEdit', 'EnterWorktree',   # writing; the last one makes a folder with git
                'WebFetch', 'WebSearch')
# What counts as a key file, by its name anywhere on the machine, the clone included. `.git/config` may have a token in
# the origin's address, `.mcp.json` one for an MCP server; `start-secret` is the name in docs/paca-analyst.md.
KEY_FILE_NAMES = ('.env', '.env.*', '*.pem', '*.key', '*.p12', '*.pfx', '*.secret', 'start-secret', 'id_rsa', 'id_dsa',
                  'id_ecdsa', 'id_ed25519', '.netrc', '.git-credentials', '.git/config', '.npmrc', '.pypirc',
                  '.mcp.json', 'gh-app-token.json')
# And by its place: ~ is the home folder, // the root of the file system. /proc shows the environment of a program.
KEY_FILE_PLACES = ('~/.ssh/**', '~/.gnupg/**', '~/.aws/**', '~/.azure/**', '~/.kube/**', '~/.docker/**',
                   '~/.config/devloop/**', '~/.config/gh/**', '~/.config/gcloud/**', '~/.config/git/credentials',
                   '~/.claude.json', '~/.claude/.credentials.json', '~/.claude/settings.json', '~/.codex/auth.json',
                   '//proc/**')


def project_settings(folder):
    update = shlex.join([sys.executable, str(KIT_FOLDER / 'bin' / 'devloop'), 'analyst_clone', 'update',
                         '--folder', str(folder)])
    hook = {'type': 'command', 'command': update, 'timeout': ANALYST_HOOK_TIMEOUT_SECONDS}
    key_files = [*(f'//**/{name}' for name in KEY_FILE_NAMES), *KEY_FILE_PLACES]
    return {'hooks': {'UserPromptSubmit': [{'hooks': [hook]}]},
            'permissions': {'deny': [*DENIED_TOOLS, *(f'Read({path})' for path in key_files)]}}
