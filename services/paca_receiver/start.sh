#!/usr/bin/env bash
# Start paca-receiver in its own detached tmux session (not a CAO session), once.
#   services/paca_receiver/start.sh          start if it is not running
#   services/paca_receiver/start.sh status   is it running, and its last log lines
#   services/paca_receiver/start.sh stop     stop it
# Prefer services/paca_receiver/devloop-paca-receiver.service when your user services survive logout (loginctl linger).
set -euo pipefail
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
NAME="${DEVLOOP_PACA_RECEIVER_SESSION:-devloop-paca-receiver}"
case "${1:-start}" in
  start)
    if tmux has-session -t "=$NAME" 2>/dev/null; then echo "RUNNING $NAME"; exit 0; fi
    tmux new-session -d -s "$NAME" -c "$KIT" "python3 '$KIT/bin/devloop' paca_receiver"
    sleep 2
    tmux has-session -t "=$NAME" 2>/dev/null && echo "STARTED $NAME" \
      || { echo "FAILED to start $NAME: run bin/devloop paca_receiver to see why"; exit 1; }
    ;;
  status)
    tmux has-session -t "=$NAME" 2>/dev/null && echo "RUNNING $NAME" || echo "STOPPED $NAME"
    tail -n 5 "$KIT/state/paca-receiver/log.md" 2>/dev/null || true
    ;;
  stop)
    tmux kill-session -t "=$NAME" 2>/dev/null && echo "STOPPED $NAME" || echo "NOT_RUNNING $NAME"
    ;;
  *) echo "usage: $0 [start|status|stop]"; exit 2 ;;
esac
