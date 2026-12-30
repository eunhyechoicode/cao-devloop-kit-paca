# Starts, shows and stops a program of services/ in its own detached tmux session. No person calls this file: the
# start.sh of each program reads it in with `source`, after it has set
#   COMMAND            what starts the program, after bin/devloop
#   STATE_FOLDER       its folder in state/
#   SESSION_SETTING    the setting that names its session
#   SESSION_VARIABLE   the environment variable that names it instead
set -euo pipefail
LAST_LINES=20       # so many of the program's lines are shown when a start failed
# True in a session where nothing but the program is: one window with one pane, no pipe, a window that ends with the
# program, and no hook of the user's that tmux runs only after the commands of a start.
PROGRAM_IS_ALONE='#{==:#{session-created[0]}#{window-linked[0]}#{session_windows} #{window_panes} #{pane_pipe} '
PROGRAM_IS_ALONE+='#{remain-on-exit},1 1 0 off}'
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

# Ends the copy that a start has tmux make, if it is still there. Its process lives only as long as its pipe: that ends
# with the session, and when a pipe of the user's takes its place.
end_copy() {
  local process pane
  {
    read -r process pane < "$COPY" && kill -0 "$process" && tmux pipe-pane -t "$pane"
    rm -f "$COPY"
  } 2>/dev/null || true         # a failure here would be the exit code of the start
}

# What the program of this start wrote last: the copy without its first line and without the colors that Python gives a
# traceback in a window, as a token with a color in it would not be found.
show_last_lines() {
  sed $'1d; s/\e\\[[0-9;]*m//g; s/\r$//' "$COPY" 2>/dev/null \
    | python3 "$KIT/bin/devloop" leak_check --hide-secrets | tail -n "$LAST_LINES" || true
}

case "${1:-start}" in
  start)
    if tmux has-session -t "=$NAME" 2>/dev/null; then echo "RUNNING $NAME"; exit 0; fi
    # The session ends with its program, and its window with it. So until this script ends tmux also copies what the
    # program writes to a file, after a line with the process of the copy and the pane. One call of tmux does both, so
    # that nothing is missing. Where the program is not alone, or no file can be made, it starts without a copy.
    COPY="$(mktemp /tmp/devloop-start.XXXXXX 2>/dev/null || true)"      # a name that tmux and a shell take as it is
    APOSTROPHE="'\\''"             # as tmux reads one in the name of the session
    trap end_copy EXIT              # also when somebody stops this script
    tmux new-session -d -s "$NAME" -c "${KIT//\#/##}" "python3 '$KIT/bin/devloop' $COMMAND" \
      \; if-shell -F -t "=$NAME:" "${COPY:+$PROGRAM_IS_ALONE}" \
      "pipe-pane -t '=${NAME//\'/$APOSTROPHE}:' 'echo \$\$ #{pane_id} > $COPY && exec cat >> $COPY'"
    sleep 2
    if tmux has-session -t "=$NAME" 2>/dev/null; then echo "STARTED $NAME"; exit 0; fi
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
