#!/usr/bin/env bash
# Start jira-dispatch in its own detached tmux session (not a CAO session), once.
#   jira-dispatch/start.sh          start if it is not running
#   jira-dispatch/start.sh status   is it running, and its last log lines
#   jira-dispatch/start.sh stop     stop it
# Prefer systemd/devloop-dispatch.service when your user services survive logout (loginctl linger).
set -euo pipefail
KIT="$(cd "$(dirname "$0")/.." && pwd)"
NAME="${DEVLOOP_DISPATCH_SESSION:-devloop-dispatch}"
case "${1:-start}" in
  start)
    if tmux has-session -t "=$NAME" 2>/dev/null; then echo "RUNNING $NAME"; exit 0; fi
    tmux new-session -d -s "$NAME" -c "$KIT" "python3 '$KIT/jira-dispatch/dispatch.py' run"
    sleep 2
    tmux has-session -t "=$NAME" 2>/dev/null && echo "STARTED $NAME" || { echo "FAILED to start $NAME"; exit 1; }
    ;;
  status)
    tmux has-session -t "=$NAME" 2>/dev/null && echo "RUNNING $NAME" || echo "STOPPED $NAME"
    tail -n 5 "$KIT/state/dispatch/log.md" 2>/dev/null || true
    ;;
  stop)
    tmux kill-session -t "=$NAME" 2>/dev/null && echo "STOPPED $NAME" || echo "NOT_RUNNING $NAME"
    ;;
  *) echo "usage: $0 [start|status|stop]"; exit 2 ;;
esac
