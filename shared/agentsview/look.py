"""One look into AgentsView, which keeps the sessions of all agents of this machine: the sessions are read in, and then
one permitted subcommand reads. Library only.

What AgentsView does with its arguments, variables and server is taken from the documents and the source of 0.53.0. Its
session commands read through a server on this machine, which the sync starts when none runs. AgentsView would replace a
server of an older version. With AGENTSVIEW_NO_DAEMON it neither starts nor replaces one, so the kit leaves that out for
one call only: the sync, when no server runs."""
import os
import pwd
import time

from shared.agentsview.permitted_looks import is_answer_of, is_permitted_look, permitted_forms
from shared.agentsview.run_agentsview import run_agentsview
from shared.agentsview.settings_file import why_look_would_leave_machine
from shared.connections import AGENTSVIEW_LOOK_TIMEOUT_SECONDS, AGENTSVIEW_SERVER_IDLE_SECONDS
from shared.team.roles import Provider

# What `daemon status` prints then, which passes over a read-only server. A read does not tell it: with a server of
# another API version it is refused in the same words as without one.
NO_SERVER_RUNS = b'No agentsview daemon is running.\n'


class LookFailed(Exception):
    """The message is one sentence of the kit, with nothing that AgentsView printed."""


def look_into_agentsview(cfg, arguments):
    """What AgentsView printed for these arguments, such as ['session', 'get', ID]: its JSON form, also without --json
    among them."""
    if not is_permitted_look(arguments):
        raise LookFailed(f'this look is not permitted, only these are: {permitted_forms()}')
    home = pwd.getpwuid(os.getuid()).pw_dir
    if reason := why_look_would_leave_machine(home):
        raise LookFailed(reason)
    try:
        return sync_and_read(arguments, agentsview_environment(cfg, home),
                             time.monotonic() + AGENTSVIEW_LOOK_TIMEOUT_SECONDS)
    except TimeoutError:
        raise LookFailed(f'AgentsView was not ready after {AGENTSVIEW_LOOK_TIMEOUT_SECONDS} s') from None
    except OSError:
        raise LookFailed('AgentsView could not be started on this machine') from None


def agentsview_environment(cfg, home):
    """All the variables that AgentsView gets. A server that it starts gets them from it."""
    return {'PATH': os.environ['PATH'], 'HOME': home,
            'CLAUDE_PROJECTS_DIR': cfg['conversation_folders'][Provider.CLAUDE_CODE],
            'CODEX_SESSIONS_DIR': cfg['conversation_folders'][Provider.CODEX],
            'AGENTSVIEW_DAEMON_IDLE_TIMEOUT': f'{AGENTSVIEW_SERVER_IDLE_SECONDS}s',
            'AGENTSVIEW_DISABLE_UPDATE_CHECK': '1', 'AGENTSVIEW_TELEMETRY_ENABLED': '0'}


def sync_and_read(arguments, environment, deadline):
    _, subcommand, *rest = arguments
    leaves_servers_alone = environment | {'AGENTSVIEW_NO_DAEMON': '1'}
    server_runs = does_a_server_run(leaves_servers_alone, deadline)
    # AgentsView decides whether it can use that server as it is: if not, it refuses this read.
    one_session = ['session', 'list', '--local', '--json', '--limit', '1']
    if server_runs and run_agentsview(one_session, leaves_servers_alone, deadline) is None:
        raise LookFailed('the server of AgentsView that runs is of another version than the program, or does not '
                         'answer, and the kit leaves it as it is')
    if run_agentsview(['source', 'sync', '--rescan'], leaves_servers_alone if server_runs else environment,
                      deadline) is None:
        raise LookFailed('AgentsView could not read the sessions in')
    # The sync starts none beside a read-only server, such as the one for a copy in PostgreSQL. That would answer then.
    if not server_runs and not does_a_server_run(leaves_servers_alone, deadline):
        raise LookFailed('AgentsView has no server for the archive of this machine, and a read-only one would answer '
                         'from elsewhere')
    answer = run_agentsview(['session', subcommand, '--local', '--json', *rest], leaves_servers_alone, deadline)
    if answer is None:
        raise LookFailed('AgentsView refused the look: a value may be wrong, or the session unknown')
    if not is_answer_of(subcommand, answer):
        raise LookFailed(f'what AgentsView printed is not the JSON form of session {subcommand}')
    return answer


def does_a_server_run(environment, deadline):
    status = run_agentsview(['daemon', 'status'], environment, deadline)
    if status is None:
        raise LookFailed('AgentsView did not say whether its server runs')
    return status != NO_SERVER_RUNS
