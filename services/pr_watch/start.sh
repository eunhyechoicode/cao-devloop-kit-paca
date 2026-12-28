#!/usr/bin/env bash
# Start pr-watch in its own detached tmux session (not a CAO session), once.
#   services/pr_watch/start.sh          start if it is not running
#   services/pr_watch/start.sh status   is it running, and its last log lines
#   services/pr_watch/start.sh stop     stop it
# Prefer services/pr_watch/devloop-watch.service when your user services survive logout (loginctl linger).
set -euo pipefail
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
NAME="${DEVLOOP_WATCH_SESSION:-devloop-watch}"
case "${1:-start}" in
  start)
    if tmux has-session -t "=$NAME" 2>/dev/null; then echo "RUNNING $NAME"; exit 0; fi
    tmux new-session -d -s "$NAME" -c "$KIT" "python3 '$KIT/bin/devloop' pr_watch run"
    sleep 2
    tmux has-session -t "=$NAME" 2>/dev/null && echo "STARTED $NAME" \
      || { echo "FAILED to start $NAME: run bin/devloop pr_watch run to see why"; exit 1; }
    ;;
  status)
    tmux has-session -t "=$NAME" 2>/dev/null && echo "RUNNING $NAME" || echo "STOPPED $NAME"
    tail -n 5 "$KIT/state/watch/log.md" 2>/dev/null || true
    ;;
  stop)
    tmux kill-session -t "=$NAME" 2>/dev/null && echo "STOPPED $NAME" || echo "NOT_RUNNING $NAME"
    ;;
  *) echo "usage: $0 [start|status|stop]"; exit 2 ;;
esac
