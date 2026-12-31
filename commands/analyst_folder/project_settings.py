"""What Claude Code reads in the Analyst's folder: the project settings, with the hook that updates the clone, what the
Analyst must not use or read and the one tool that it may, and the MCP server with that tool. The names are those of
Claude Code's documentation: settings, hooks, permissions, MCP and tools reference."""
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
SEARCH_SERVER, SEARCH_TOOL = 'devloop-search', 'search_code'
SEARCH_TOOL_RULE = f'mcp__{SEARCH_SERVER}__{SEARCH_TOOL}'       # so the permissions name a tool of an MCP server


def project_settings(folder):
    hook = {'type': 'command', 'command': shlex.join(analyst_clone_command('update', folder)),
            'timeout': ANALYST_HOOK_TIMEOUT_SECONDS}
    key_files = [*(f'//**/{name}' for name in KEY_FILE_NAMES), *KEY_FILE_PLACES]
    return {'hooks': {'UserPromptSubmit': [{'hooks': [hook]}]},
            'enabledMcpjsonServers': [SEARCH_SERVER],       # without it Claude Code asks before it starts the server
            'permissions': {'allow': [SEARCH_TOOL_RULE],
                            'deny': [*DENIED_TOOLS, *(f'Read({path})' for path in key_files)]}}


def mcp_servers(folder):
    """The content of the folder's .mcp.json."""
    python, *args = analyst_clone_command('search', folder)
    return {'mcpServers': {SEARCH_SERVER: {'type': 'stdio', 'command': python, 'args': args}}}


def analyst_clone_command(form, folder):
    return [sys.executable, str(KIT_FOLDER / 'bin' / 'devloop'), 'analyst_clone', form, '--folder', str(folder)]
