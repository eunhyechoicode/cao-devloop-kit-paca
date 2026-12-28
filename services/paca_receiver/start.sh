#!/usr/bin/env bash
# Start devloop-paca-receiver in its own detached tmux session (not a CAO session), once.
#   services/paca_receiver/start.sh          start if it is not running
#   services/paca_receiver/start.sh status   is it running, and its last log lines
#   services/paca_receiver/start.sh stop     stop it
# Prefer services/paca_receiver/devloop-paca-receiver.service when your user services survive logout (loginctl linger).
set -euo pipefail
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
NAME="${DEVLOOP_PACA_RECEIVER_SESSION:-$(python3 "$KIT/bin/devloop" workplace get paca_receiver.name)}"
# Each start.sh gives its session the folder of its kit, with ## for a #, which tmux reads as a format.
# Without -u and a UTF-8 locale tmux prints a _ for each letter such as é.
FOLDER="$(tmux -u display-message -p -t "=$NAME:" '#{session_path}' 2>/dev/null || true)"
if [ ! "$FOLDER" -ef "$KIT" ] && { [ -n "$FOLDER" ] || tmux has-session -t "=$NAME" 2>/dev/null; }; then
  echo "OTHER_KIT $NAME runs from ${FOLDER:-a folder that tmux does not name}${FOLDER:+, which is not this kit}:" \
    "nothing was started or stopped"
  echo "hint: give this kit's program a name of its own, paca_receiver.name in workplace.local.toml." \
    "When that kit is gone or was moved here: tmux kill-session -t '=$NAME'"
  exit 1
fi
case "${1:-start}" in
  start)
    if tmux has-session -t "=$NAME" 2>/dev/null; then echo "RUNNING $NAME"; exit 0; fi
    tmux new-session -d -s "$NAME" -c "${KIT//\#/##}" "python3 '$KIT/bin/devloop' paca_receiver"
    sleep 2
    tmux has-session -t "=$NAME" 2>/dev/null && echo "STARTED $NAME" \
      || { echo "FAILED to start $NAME: run bin/devloop paca_receiver to see why"; exit 1; }
    ;;
  status)
    tmux has-session -t "=$NAME" 2>/dev/null && echo "RUNNING $NAME" || echo "STOPPED $NAME"
    tail -n 5 "$KIT/state/devloop-paca-receiver/log.md" 2>/dev/null || true
    ;;
  stop)
    [ "$FOLDER" -ef "$KIT" ] && tmux kill-session -t "=$NAME" 2>/dev/null \
      && echo "STOPPED $NAME" || echo "NOT_RUNNING $NAME"
    ;;
  *) echo "usage: $0 [start|status|stop]"; exit 2 ;;
esac
