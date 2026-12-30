# Starts, shows and stops a program of services/ in its own detached tmux session. No person calls this file: the
# start.sh of each program reads it in with `source`, after it has set
#   COMMAND            what starts the program, after bin/devloop
#   STATE_FOLDER       its folder in state/
#   SESSION_SETTING    the setting that names its session
#   SESSION_VARIABLE   the environment variable that names it instead
set -euo pipefail
LAST_LINES=20       # so many of the program's lines are shown when a start failed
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

# From now on the session ends with its program, as tmux does it. Has the program ended before, the session ends here.
let_session_end() {
  local ended
  ended="$(tmux set-option -w -u -t "=$NAME:" remain-on-exit \; set-option -w -u -q -t "=$NAME:" remain-on-exit-format \
    \; display-message -p -t "=$NAME:" '#{pane_dead}' 2>/dev/null || true)"
  if [ "$ended" = 1 ]; then tmux kill-session -t "=$NAME" 2>/dev/null || true; fi
}

# What the program wrote last, from its window. -J makes one line of a long one that the window broke: a token in two
# parts would not be found.
show_last_lines() {
  local written
  written="$(tmux -u capture-pane -p -J -S - -t "=$NAME:" 2>/dev/null || true)"
  printf '%s' "$written" | python3 "$KIT/bin/devloop" leak_check --hide-secrets | tail -n "$LAST_LINES" || true
}

case "${1:-start}" in
  start)
    if tmux has-session -t "=$NAME" 2>/dev/null; then echo "RUNNING $NAME"; exit 0; fi
    # Until this script ends, the window stays when the program ends, without the line that tmux adds then. One call of
    # tmux does it all, so that no program ends too early for it.
    tmux new-session -d -s "$NAME" -c "${KIT//\#/##}" "python3 '$KIT/bin/devloop' $COMMAND" \
      \; set-option -w -t "=$NAME:" remain-on-exit on \; set-option -w -q -t "=$NAME:" remain-on-exit-format ''
    trap let_session_end EXIT       # also when somebody stops this script
    sleep 2
    if [ "$(tmux display-message -p -t "=$NAME:" '#{pane_dead}' 2>/dev/null)" = 0 ]; then
      echo "STARTED $NAME"
      exit 0
    fi
    echo "FAILED to start $NAME: run bin/devloop $COMMAND to see why"
    show_last_lines
    exit 1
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
