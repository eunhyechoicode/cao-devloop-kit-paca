# Starts, shows and stops a program of services/ in its own detached tmux session. No person calls this file: the
# start.sh of each program reads it in with `source`, after it has set
#   COMMAND            what starts the program, after bin/devloop
#   STATE_FOLDER       its folder in state/
#   SESSION_SETTING    the setting that names its session
#   SESSION_VARIABLE   the environment variable that names it instead
set -euo pipefail
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
NAME="${!SESSION_VARIABLE:-$(python3 "$KIT/bin/devloop" workplace get "$SESSION_SETTING")}"
# Each start.sh gives its session the folder of its kit, with ## for a #, which tmux reads as a format.
# Without -u and a UTF-8 locale tmux prints a _ for each letter such as é.
FOLDER="$(tmux -u display-message -p -t "=$NAME:" '#{session_path}' 2>/dev/null || true)"
if [ ! "$FOLDER" -ef "$KIT" ] && { [ -n "$FOLDER" ] || tmux has-session -t "=$NAME" 2>/dev/null; }; then
  echo "OTHER_KIT $NAME runs from ${FOLDER:-a folder that tmux does not name}${FOLDER:+, which is not this kit}:" \
    "nothing was started or stopped"
  echo "hint: give this kit's program a name of its own, $SESSION_SETTING in workplace.local.toml." \
    "When that kit is gone or was moved here: tmux kill-session -t '=$NAME'"
  exit 1
fi
case "${1:-start}" in
  start)
    if tmux has-session -t "=$NAME" 2>/dev/null; then echo "RUNNING $NAME"; exit 0; fi
    tmux new-session -d -s "$NAME" -c "${KIT//\#/##}" "python3 '$KIT/bin/devloop' $COMMAND"
    sleep 2
    tmux has-session -t "=$NAME" 2>/dev/null && echo "STARTED $NAME" \
      || { echo "FAILED to start $NAME: run bin/devloop $COMMAND to see why"; exit 1; }
    ;;
  status)
    tmux has-session -t "=$NAME" 2>/dev/null && echo "RUNNING $NAME" || echo "STOPPED $NAME"
    tail -n 5 "$KIT/state/$STATE_FOLDER/log.md" 2>/dev/null || true
    ;;
  stop)
    [ "$FOLDER" -ef "$KIT" ] && tmux kill-session -t "=$NAME" 2>/dev/null \
      && echo "STOPPED $NAME" || echo "NOT_RUNNING $NAME"
    ;;
  *) echo "usage: $0 [start|status|stop]"; exit 2 ;;
esac
