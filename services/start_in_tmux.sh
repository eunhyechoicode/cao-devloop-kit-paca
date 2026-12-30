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

# Ends what a start added to its session: the copy of what the program writes. The name may be another start's by now,
# and a new tmux server gives the same pane ids again: only the pane with this start's process is the right one.
end_copy() {
  tmux if-shell -F -t "$PANE" "#{==:#{pane_pid},$PROCESS}" "pipe-pane -t $PANE" 2>/dev/null || true
  rm -f "$COPY" 2>/dev/null || true         # a failure here would be the exit code of the start
}

# The command that writes the copy. tmux reads it as a format with the time in it, so a # of the path is ## and a % is
# %%. Then a shell reads it, so an ' is '\''. The '' after ## is nothing to the shell; without it tmux does not make
# one # of the two when a [ follows.
copy_command() {
  local path="$COPY" apostrophe="'\\''" number_sign="##''"
  path="${path//\'/$apostrophe}"
  path="${path//\#/$number_sign}"
  echo "cat > '${path//%/%%}'"
}

# What the program of this start wrote last, without the colors that Python gives a traceback in a window: a token with
# a color in it would not be found.
show_last_lines() {
  sed $'s/\e\\[[0-9;]*m//g; s/\r$//' "$COPY" | python3 "$KIT/bin/devloop" leak_check --hide-secrets \
    | tail -n "$LAST_LINES" || true
}

case "${1:-start}" in
  start)
    if tmux has-session -t "=$NAME" 2>/dev/null; then echo "RUNNING $NAME"; exit 0; fi
    # The session ends with its program, and its window with it. So tmux also copies what the program writes to a file,
    # until this script ends. One call of tmux does both, so that the copy has the first line too.
    # The program starts without a copy too: when no file can be made, or when tmux gives the session another name, as
    # it does when there is a dot in it. ^.{top-left} is the program's pane also when a hook of the user opened another.
    COPY="$(mktemp 2>/dev/null || true)" PANE='' PROCESS='' CODE=1
    trap end_copy EXIT              # also when somebody stops this script
    if [[ $COPY == [!/]* ]]; then COPY="$PWD/$COPY"; fi         # the tmux server runs in another folder
    MADE="$(tmux new-session -d -P -F '#{pane_id} #{pane_pid}' -s "$NAME" -c "${KIT//\#/##}" \
      "python3 '$KIT/bin/devloop' $COMMAND" \
      ${COPY:+\; pipe-pane -t "=$NAME:^.{top-left}" "$(copy_command)"} 2>&1)" || CODE=$?
    if [[ ! $MADE =~ (%[0-9]+)\ ([0-9]+) ]]; then echo "$MADE" >&2; exit "$CODE"; fi
    PANE="${BASH_REMATCH[1]}" PROCESS="${BASH_REMATCH[2]}"
    sleep 2
    if tmux has-session -t "=$NAME" 2>/dev/null; then echo "STARTED $NAME"; exit 0; fi
    echo "FAILED to start $NAME: run bin/devloop $COMMAND to see why"
    if [ -n "$COPY" ]; then show_last_lines; fi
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
