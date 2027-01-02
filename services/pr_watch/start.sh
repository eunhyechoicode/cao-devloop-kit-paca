#!/usr/bin/env bash
# Start devloop-pr-watch in its own detached tmux session (not a CAO session), once.
#   services/pr_watch/start.sh          start if it is not running
#   services/pr_watch/start.sh status   is it running, also as a unit, and its last log lines
#   services/pr_watch/start.sh stop     stop it
# Prefer services/pr_watch/devloop-pr-watch.service when your user services survive logout (loginctl linger).
COMMAND='pr_watch run'
STATE_FOLDER=devloop-pr-watch
SESSION_SETTING=watch.name
SESSION_VARIABLE=DEVLOOP_WATCH_SESSION
source "$(dirname "$0")/../start_in_tmux.sh"
