#!/usr/bin/env bash
# Start devloop-paca-receiver in its own detached tmux session (not a CAO session), once.
#   services/paca_receiver/start.sh          start if it is not running
#   services/paca_receiver/start.sh status   is it running, also as a unit, and its last log lines
#   services/paca_receiver/start.sh stop     stop it
# Prefer services/paca_receiver/devloop-paca-receiver.service when your user services survive logout (loginctl linger).
COMMAND=paca_receiver
STATE_FOLDER=devloop-paca-receiver
SESSION_SETTING=paca_receiver.name
SESSION_VARIABLE=DEVLOOP_PACA_RECEIVER_SESSION
source "$(dirname "$0")/../start_in_tmux.sh"
