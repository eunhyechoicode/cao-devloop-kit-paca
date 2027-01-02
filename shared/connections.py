"""Every connection of the kit: those of its Python code, with the seconds that it fixes for them, and that of
setup/clones.sh, which calls GitHub with the program gh. Library only.

Here a wait by the clock for something on this machine, such as a program or the kit's own records, is a connection too.
An interval or a limit that a person may change stands in workplace.toml, and its entry in CONNECTIONS names it.
A change of a setting that an entry names holds from the next round of its program, without a restart.
"""
from dataclasses import dataclass
from enum import StrEnum

# Paca and the Analyst's tool to the receiver.
CONNECTION_TIMEOUT_SECONDS = 10     # for one connection, from the handshake to the answer
REPLY_SENDING_SECONDS = 2           # of these, kept to send the answer to a request to start a draft
# Longer than CONNECTION_TIMEOUT_SECONDS. start_tool.py is copied to another machine alone, so it has this number too.
START_TOOL_ANSWER_TIMEOUT_SECONDS = 15

CHECK_EVERY_SECONDS = 5     # between two looks of the receiver at the records of this machine

PACA_REQUEST_TIMEOUT_SECONDS = 20
LAST_ERRORS_SECONDS = 5     # for the last lines of errors of Paca's MCP server that has ended

GITHUB_REQUEST_TIMEOUT_SECONDS = 30
GH_TIMEOUT_SECONDS = 60             # for one command of gh
DOWNLOAD_TIMEOUT_SECONDS = 60       # for one file of the webhook plugin's release
ANALYST_UPDATE_TIMEOUT_SECONDS = 20     # for one update of the Analyst's clone, all of it: a person waits for it
ANALYST_COMMIT_SECONDS = 2              # of these, kept to read the clone's commit for the line about a failure
# Longer than ANALYST_UPDATE_TIMEOUT_SECONDS: of a hook that Claude Code cuts off the Analyst gets no line.
ANALYST_HOOK_TIMEOUT_SECONDS = 30
# For one search in the Analyst's clone, with its wait for the lock. Shorter than ANALYST_UPDATE_TIMEOUT_SECONDS without
# ANALYST_COMMIT_SECONDS: an update that has to wait for one search still has time for its own work.
ANALYST_SEARCH_TIMEOUT_SECONDS = 10

LOCK_SECONDS = 10           # the merge gate waits so long for the lock on the records, and again for that on auto-merge
LOCK_RETRY_SECONDS = 0.1    # between two tries to get one
# For a merge gate that does not get the lock on the records, from before its wait for it: that wait, the one for the
# lock on auto-merge, the look at the pull request and the turn-off.
TURN_OFF_WITHOUT_RECORDS_SECONDS = 100
TURN_OFF_SECONDS = 40       # of these, kept for the turn-off: the look before it ends so much earlier
# Of devloop-pr-watch for the merge gate about one Story: one look must not hang on it, and the next one tries again.
# Longer than two times LOCK_SECONDS and GH_TIMEOUT_SECONDS together, or it would cut off a gate that only waits, and
# longer than TURN_OFF_WITHOUT_RECORDS_SECONDS.
GATE_SECONDS = 120

CAO_REQUEST_TIMEOUT_SECONDS = 20
QUIET_SECONDS = 3       # without output, before a session counts as ready: longer than CAO's 2 from paste to Enter
# For a session to be empty, and for its answer. Under two times QUIET_SECONDS no session would ever count as ready, and
# the receiver reads no board while it waits.
SESSION_TIMEOUT_SECONDS = 120
LAUNCH_TIMEOUT_SECONDS = 180        # until CAO shows the agent that was launched
LAUNCH_CHECK_EVERY_SECONDS = 3      # between two looks whether it does
ADD_TIMEOUT_SECONDS = 600           # for one agent that is added: CAO answers when it is ready

ALERT_WEBHOOK_TIMEOUT_SECONDS = 15
ALERT_COMMAND_TIMEOUT_SECONDS = 30  # longer than the webhook's: a command may itself call a service
LOST_ALERT_RETRY_SECONDS = 300      # between two tries of the alert of wrong settings, while no channel takes it
TOOL_TIMEOUT_SECONDS = 60           # for a search tool's --version, and for its --help
# For one look into AgentsView, its sync and its read together. Shorter than the 120 s after which Claude Code cuts a
# command off, unless its agent names another time: so the conductor gets the sentence that says what went wrong.
AGENTSVIEW_LOOK_TIMEOUT_SECONDS = 100
# After so long without a request a server that a look started ends by itself: longer than from the sync to the read.
AGENTSVIEW_SERVER_IDLE_SECONDS = 60
# For ChunkHound's index of one clone. In the old team's container 296 files took 32 s: at that rate this is enough for
# about 8,000. An index that needs longer never gets complete through the kit, so there is room. Not more, as `devloop
# team up` starts no agent before the last clone is done, and waits so long for each one in which ChunkHound hangs.
CHUNKHOUND_INDEX_TIMEOUT_SECONDS = 900
KIT_COMMIT_TIMEOUT_SECONDS = 10     # for git, which is asked for the kit's commit


class ConnectionWay(StrEnum):
    """How one side reaches the other. A program on this machine that is asked once counts as an API call."""
    WEBHOOK = 'webhook'         # one side tells the other that something happened, and needs no answer
    API_CALL = 'API call'       # one side asks when it needs the answer
    POLLING = 'polling'         # one side asks again and again, whether something happened or not


@dataclass(frozen=True)
class Connection:
    opened_by: str              # from
    to: str
    way: ConnectionWay
    started_by: str
    how_often: str
    settings: tuple[str, ...]   # those with its interval and its limits, by the names that dotted() takes
    time_limit: str             # what the code fixes; for an HTTP request of the kit it holds for each wait in it
    on_failure: str
    files: tuple[str, ...]      # that do it


CONNECTIONS = (
    Connection(
        opened_by='Paca', to='devloop-paca-receiver', way=ConnectionWay.WEBHOOK,
        started_by='a task that is created or changed, or a new comment',
        how_often='at once, for each event; it is only a hint to read the board',
        settings=('paca_receiver.max_age_seconds',),
        time_limit=f'{CONNECTION_TIMEOUT_SECONDS} s for one connection',
        on_failure='Paca does not send it again: the next regular read of the board finds what it was about, but not a '
                   'comment that was to start a draft',
        files=('services/paca_receiver/receiver.py', 'services/paca_receiver/request_handler.py',
               'services/paca_receiver/board_webhook.py')),
    Connection(
        opened_by="the Analyst's tool start_draft", to='devloop-paca-receiver', way=ConnectionWay.API_CALL,
        started_by='a person who approves a draft in the chat with the Analyst',
        how_often='once for each draft',
        settings=('paca_receiver.max_age_seconds',),
        time_limit=f'{START_TOOL_ANSWER_TIMEOUT_SECONDS} s for the tool; {CONNECTION_TIMEOUT_SECONDS} s for the '
                   f'receiver, {REPLY_SENDING_SECONDS} of them to send the answer',
        on_failure='the tool gives the Analyst the words for the person, and does not try again',
        files=('agents/analyst/start_tool.py', 'services/paca_receiver/request_handler.py',
               'services/paca_receiver/start_draft.py')),
    Connection(
        opened_by='devloop-paca-receiver', to='Paca', way=ConnectionWay.API_CALL,
        started_by='its own start, a board event, the end of a Story, a clearing that can go on, or the interval',
        how_often=f'soon after each of these; the interval is looked at every {CHECK_EVERY_SECONDS} s',
        settings=('paca_receiver.read_interval_seconds',),
        time_limit=f'{PACA_REQUEST_TIMEOUT_SECONDS} s for one request',
        on_failure='the next read tries again; the user is told after paca_receiver.read_error_limit in a row',
        files=('services/paca_receiver/board_reader.py', 'shared/paca/api.py')),
    Connection(
        opened_by='devloop-paca-receiver, to start a draft', to='Paca', way=ConnectionWay.API_CALL,
        started_by="a request of the Analyst's tool start_draft",
        how_often='once for each request',
        settings=(),
        time_limit=f'{PACA_REQUEST_TIMEOUT_SECONDS} s for one request',
        on_failure='nothing is tried again: the answer is refused, unknown, or started with its comment missing',
        files=('services/paca_receiver/start_draft.py', 'shared/paca/api.py')),
    Connection(
        opened_by='devloop-paca-receiver, to start a draft by a comment', to='Paca', way=ConnectionWay.API_CALL,
        started_by='a board event about a new comment, when paca.accounts.analyst is set',
        how_often='once for each of these events, one after the other, also while the sessions are cleared',
        settings=(),
        time_limit=f'{PACA_REQUEST_TIMEOUT_SECONDS} s for one request',
        on_failure='nothing is tried again, and a lost event starts nothing until the person comments again; a comment '
                   'on the draft says that it was not started, or that this is not known, and the user gets one alert '
                   "when that comment fails; of a person's comment that could not be read only the log knows",
        files=('services/paca_receiver/comment_reader.py', 'services/paca_receiver/start_by_comment.py',
               'services/paca_receiver/start_draft.py', 'services/paca_receiver/tell_failed_start.py',
               'shared/paca/api.py')),
    Connection(
        opened_by='a command of the kit', to='Paca', way=ConnectionWay.API_CALL,
        started_by='an agent, a person or devloop-pr-watch that runs a command which reads or writes tasks, status, '
                   'assignees, custom fields or comments, or logs time',
        how_often='when it is needed',
        settings=(),
        time_limit=f'{PACA_REQUEST_TIMEOUT_SECONDS} s for one request',
        on_failure='the command says so; a refused write stops the Story, and the next devloop story makes up for one '
                   'that failed otherwise, but not for the comment with the table of a merged Story, nor for its '
                   'numbers in custom fields or its logged time',
        files=('shared/paca/api.py',)),
    Connection(
        opened_by="devloop story, with Paca's Git integration", to='Paca', way=ConnectionWay.API_CALL,
        started_by='a command that changes the record of a Story whose pull request is not linked to each of its tasks',
        how_often='once for each task while the pull request is open, and once more after the merge; without a linked '
                  'repository each such command asks whether there is one now',
        settings=(),
        time_limit=f'{PACA_REQUEST_TIMEOUT_SECONDS} s for one request, in which Paca asks GitHub for the pull request',
        on_failure='the command says so and goes on; the next one tries again, until the Story is closed',
        files=('commands/story_commands/pull_request_on_board.py', 'shared/paca/git_integration.py',
               'shared/paca/api.py')),
    Connection(
        opened_by="Paca's MCP server, which devloop paca_mcp starts", to='Paca', way=ConnectionWay.API_CALL,
        started_by='its own start, and the conductor, who calls one of its tools',
        how_often='when it is needed',
        settings=(),
        time_limit=f'none for a call; {LAST_ERRORS_SECONDS} s for the last errors of a server that has ended',
        on_failure='the conductor gets the error of the server; when the server ends, so does devloop paca_mcp',
        files=('commands/paca_mcp.py',)),
    Connection(
        opened_by='devloop-pr-watch', to='GitHub', way=ConnectionWay.POLLING,
        started_by='the interval: GitHub does not call the kit',
        how_often='once in each look, for the pull requests of the Stories',
        settings=('watch.interval_seconds', 'watch.renotify_seconds'),
        time_limit=f'{GITHUB_REQUEST_TIMEOUT_SECONDS} s for one request',
        on_failure='the next look tries again; the user is told after watch.poll_error_limit in a row',
        files=('services/pr_watch/watch.py', 'shared/github/api.py')),
    Connection(
        opened_by='the kit, as its GitHub App', to='GitHub', way=ConnectionWay.API_CALL,
        started_by='a review, a check, an issue for the user, the merge gate, or the choice of the next Story',
        how_often='when it is needed',
        settings=(),
        time_limit=f'{GITHUB_REQUEST_TIMEOUT_SECONDS} s for one request',
        on_failure='a command ends with the error; an alert still goes to the webhook and the command for alerts; the '
                   'choice of a Story is made again at the next read of the board',
        files=('shared/github/api.py',)),
    Connection(
        opened_by='the merge gate, with the program gh', to='GitHub', way=ConnectionWay.API_CALL,
        started_by='auto-merge that has to be turned on or off',
        how_often='when it is needed',
        settings=(),
        time_limit=f'{GH_TIMEOUT_SECONDS} s for one command of gh; without the lock on the records what the '
                   f'waits for the locks left of {TURN_OFF_WITHOUT_RECORDS_SECONDS} s, {TURN_OFF_SECONDS} of them kept '
                   'for the turn-off',
        on_failure='the merge gate ends with FAILED; without the lock on the records it says HOLD record_in_use, and '
                   'why',
        files=('commands/gate/auto_merge.py', 'commands/gate/turn_off_without_records_lock.py')),
    Connection(
        opened_by='devloop repackage', to='GitHub', way=ConnectionWay.API_CALL,
        started_by="a person who prepares Paca's webhook plugin",
        how_often='once for each file of the release',
        settings=(),
        time_limit=f'{DOWNLOAD_TIMEOUT_SECONDS} s for one file',
        on_failure='the command ends with FAILED and writes nothing',
        files=('setup/repackage.py',)),
    Connection(
        opened_by='setup/clones.sh, with the program gh', to='GitHub', way=ConnectionWay.API_CALL,
        started_by='a person who sets the kit up',
        how_often="once for the owner's id, unless DEVLOOP_GIT_EMAIL is set, and once for each clone that is missing",
        settings=(),
        time_limit='none',
        on_failure='the script ends there with the error of gh; a new start keeps the clones that are made',
        files=('setup/clones.sh',)),
    Connection(
        opened_by='devloop analyst_clone, with the program git', to='GitHub', way=ConnectionWay.API_CALL,
        started_by='each message of a person to the Analyst over ACP, through a hook of Claude Code; before that once '
                   "a person who makes the Analyst's folder",
        how_often='once for each message',
        settings=(),
        time_limit=f'{ANALYST_UPDATE_TIMEOUT_SECONDS} s for one update, with the wait for another one or a search, '
                   f'which is looked at every {LOCK_RETRY_SECONDS} s; {ANALYST_COMMIT_SECONDS} of them to read the '
                   f'commit after a failure; {ANALYST_HOOK_TIMEOUT_SECONDS} s for the hook; none for the clone that is '
                   'made first',
        on_failure='the Analyst is told that its code may be old, and from which commit it is; the next message tries '
                   'again',
        files=('commands/analyst_folder/make_folder.py', 'commands/analyst_folder/project_settings.py',
               'commands/analyst_folder/run_git.py', 'commands/analyst_folder/update_clone.py')),
    Connection(
        opened_by='devloop analyst_clone make, with the program semble', to='Hugging Face', way=ConnectionWay.API_CALL,
        started_by="a person who makes the Analyst's folder",
        how_often='once for each folder, to load the model of semble',
        settings=(),
        time_limit='none: the person waits for it and can end it',
        on_failure='the command says so in one line and makes the folder all the same; nothing is tried again',
        files=('commands/analyst_folder/make_folder.py', 'commands/analyst_folder/run_semble.py')),
    Connection(
        opened_by='devloop analyst_clone search', to='semble, a program on this machine', way=ConnectionWay.API_CALL,
        started_by='the Analyst, who calls the tool search_code to find code by what it does',
        how_often='once for each search',
        settings=(),
        time_limit=f'{ANALYST_SEARCH_TIMEOUT_SECONDS} s for one search, with the wait for an update or another search, '
                   f'which is looked at every {LOCK_RETRY_SECONDS} s; then semble is ended with its process group',
        on_failure='the Analyst is told why, and to go on with its own search; nothing is tried again',
        files=('commands/analyst_folder/search_server.py', 'commands/analyst_folder/search_clone.py',
               'commands/analyst_folder/run_semble.py')),
    Connection(
        opened_by='devloop-pr-watch', to='the CAO server', way=ConnectionWay.POLLING,
        started_by='the interval',
        how_often='once in each look, for every agent',
        settings=('watch.interval_seconds', 'watch.idle_no_report_seconds', 'watch.processing_stall_seconds',
                  'watch.renotify_seconds'),
        time_limit=f'{CAO_REQUEST_TIMEOUT_SECONDS} s for one request',
        on_failure='the next look tries again; the user is told after two in a row',
        files=('services/pr_watch/watch.py', 'shared/cao/api.py')),
    Connection(
        opened_by='devloop-paca-receiver and devloop-pr-watch', to='the CAO server', way=ConnectionWay.API_CALL,
        started_by='a message for the conductor',
        how_often='when it is needed',
        settings=('paca_receiver.open_within_seconds',),
        time_limit=f'{CAO_REQUEST_TIMEOUT_SECONDS} s for one request',
        on_failure='the next read of the board, or the next look, settles whether it is sent again',
        files=('shared/cao/api.py',)),
    Connection(
        opened_by='devloop-paca-receiver', to='the CAO server', way=ConnectionWay.API_CALL,
        started_by='the clearing of the sessions before the next Story',
        how_often=f'once for each Story; while it is not safe yet, again {CHECK_EVERY_SECONDS} s after each look',
        settings=('paca_receiver.open_within_seconds',),
        time_limit=f'{CAO_REQUEST_TIMEOUT_SECONDS} s for one request; {SESSION_TIMEOUT_SECONDS} s for a session to be '
                   f'empty and again for its answer, with a look every {QUIET_SECONDS} s',
        on_failure='the Story waits and the user is told; when CAO gave no answer, the next read of the board goes on',
        files=('shared/team/clear_sessions.py', 'shared/cao/api.py')),
    Connection(
        opened_by='devloop team', to='the CAO server', way=ConnectionWay.API_CALL,
        started_by='a person who starts the team or looks at it',
        how_often='when it is needed',
        settings=(),
        time_limit=f'{CAO_REQUEST_TIMEOUT_SECONDS} s for one request; {LAUNCH_TIMEOUT_SECONDS} s for the first agent, '
                   f'with a look every {LAUNCH_CHECK_EVERY_SECONDS} s; {ADD_TIMEOUT_SECONDS} s for each other one; '
                   'none for the program cao',
        on_failure='the command ends with the error; a group that could not be set is only a WARN',
        files=('commands/team.py', 'shared/cao/api.py')),
    Connection(
        opened_by='the kit', to='the webhook for alerts, whose address is in the file that watch.notify_webhook_file '
                                'names or else in the variable that watch.notify_webhook_env names',
        way=ConnectionWay.WEBHOOK,
        started_by='an alert for the user',
        how_often='once for each alert; devloop-pr-watch repeats one that lasts, but not the one of a stopped Story or '
                  'of auto-merge that was turned off; devloop-paca-receiver repeats one about what keeps a Story from '
                  'its start',
        settings=('watch.renotify_seconds', 'watch.remind_seconds'),
        time_limit=f'{ALERT_WEBHOOK_TIMEOUT_SECONDS} s',
        on_failure='the log names it; an alert that no channel took is sent again, the one of wrong settings not '
                   f'before {LOST_ALERT_RETRY_SECONDS} s are over, and the one about a comment that started no draft '
                   'never',
        files=('shared/alerts.py', 'shared/reread_settings.py')),
    Connection(
        opened_by='the kit', to='the command for alerts, watch.notify_command, a program on this machine',
        way=ConnectionWay.API_CALL,
        started_by='an alert for the user',
        how_often='once for each alert; devloop-pr-watch repeats one that lasts, but not the one of a stopped Story or '
                  'of auto-merge that was turned off; devloop-paca-receiver repeats one about what keeps a Story from '
                  'its start',
        settings=('watch.renotify_seconds', 'watch.remind_seconds'),
        time_limit=f'{ALERT_COMMAND_TIMEOUT_SECONDS} s; then it is ended with its process group, and before that when '
                   "the program that sends the alert ends. The group is one of its own in that program's session. Not "
                   'ended is a program that starts a session or a process group of its own',
        on_failure='the log names it; an alert that no channel took is sent again, the one of wrong settings not '
                   f'before {LOST_ALERT_RETRY_SECONDS} s are over, and the one about a comment that started no draft '
                   'never',
        files=('shared/alerts.py', 'shared/reread_settings.py')),
    Connection(
        opened_by='devloop-paca-receiver', to="the kit's own records", way=ConnectionWay.POLLING,
        started_by='the interval, or a board event that comes before it is over',
        how_often=f'every {CHECK_EVERY_SECONDS} s: did a Story end, and can a clearing go on?',
        settings=(),
        time_limit='none',
        on_failure='the log names the error, and the next look comes',
        files=('services/paca_receiver/board_reader.py',)),
    Connection(
        opened_by='the merge gate', to="the lock on the kit's own records, and then the one on auto-merge",
        way=ConnectionWay.POLLING,
        started_by='a merge gate that starts while a devloop story command or another merge gate works',
        how_often=f'every {LOCK_RETRY_SECONDS} s until it has the lock',
        settings=(),
        time_limit=f'{LOCK_SECONDS} s for each of the two; none for devloop story, which waits for the merge gate. A '
                   f'gate that does not get the one on the records has {TURN_OFF_WITHOUT_RECORDS_SECONDS} s for all it '
                   'does, both waits included',
        on_failure='without the lock on the records --disarm still turns auto-merge off, and so does --guard for a '
                   'Story that is stopped or has ended; the next merge gate with a flag, or the next devloop story '
                   'command that changes the record, records it. Otherwise the merge gate says HOLD record_in_use and '
                   'does nothing',
        files=('commands/merge_gate.py', 'commands/gate/turn_off_without_records_lock.py',
               'shared/story/records.py')),
    Connection(
        opened_by='devloop-pr-watch', to='the merge gate, a program on this machine', way=ConnectionWay.POLLING,
        started_by='the interval',
        how_often='once in each look, for every Story whose auto-merge is on',
        settings=('watch.interval_seconds', 'watch.renotify_seconds'),
        time_limit=f'{GATE_SECONDS} s for one Story',
        on_failure='the conductor and the user are told, and the next look tries again',
        files=('services/pr_watch/watch.py',)),
    Connection(
        opened_by='devloop agent_tools', to='a search tool, a program on this machine', way=ConnectionWay.API_CALL,
        started_by='a person or an agent who has the section about the tools written or checked',
        how_often='when it is needed',
        settings=(),
        time_limit=f'{TOOL_TIMEOUT_SECONDS} s for its version, and for each help text',
        on_failure='its version counts as unknown, and its help text as empty',
        files=('commands/agent_tools.py',)),
    Connection(
        opened_by='devloop agentsview', to='AgentsView, a program on this machine', way=ConnectionWay.API_CALL,
        started_by="the conductor, who looks up a teammate's session",
        how_often='when it is needed; each look first has the sessions read in',
        settings=(),
        time_limit=f'{AGENTSVIEW_LOOK_TIMEOUT_SECONDS} s for one look, its sync and its read together; then the '
                   'program that the command started is ended with its process group. A server of AgentsView that the '
                   f'look started ends by itself once it is idle for {AGENTSVIEW_SERVER_IDLE_SECONDS} s',
        on_failure='the command says why in one sentence and ends with an error; nothing is tried again',
        files=('commands/agentsview.py', 'shared/agentsview/look.py', 'shared/agentsview/run_agentsview.py')),
    Connection(
        opened_by='devloop agent_tools index, devloop team up and setup/clones.sh',
        to='ChunkHound, a program on this machine, which asks the embedding provider that is set for it',
        way=ConnectionWay.API_CALL,
        started_by='a person who makes the clones, starts the team or calls the command, while ChunkHound is switched '
                   'on',
        how_often='once for each clone whose role has ChunkHound; devloop team up only when it has an agent to start',
        settings=(),
        time_limit=f'{CHUNKHOUND_INDEX_TIMEOUT_SECONDS} s for the index of one clone; then ChunkHound is ended with '
                   'its process group',
        on_failure='one line names the clone and the fault, and the next clone comes; nothing is tried again, and the '
                   'index counts as one with gaps until devloop agent_tools index --force-reindex ends without a fault',
        files=('shared/chunkhound/index_clones.py', 'shared/chunkhound/run_chunkhound.py',
               'shared/chunkhound/run_with_time_limit.py')),
    Connection(
        opened_by='devloop story open', to='git, a program on this machine', way=ConnectionWay.API_CALL,
        started_by='a Story that is opened',
        how_often='once for each Story',
        settings=(),
        time_limit=f"{KIT_COMMIT_TIMEOUT_SECONDS} s for the kit's commit",
        on_failure="the Story's record has the reason in place of the commit, and the command goes on",
        files=('commands/story_commands/settings_at_open.py',)),
)
