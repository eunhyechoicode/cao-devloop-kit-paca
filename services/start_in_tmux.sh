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
    NOTE_FOLDER=''      # shared/why_program_ended.py writes into it why the program ended
    SESSION_MADE=''     # "<pid of the tmux server> <id>": a new server gives the same ids again
    # tmux in a process group of its own. In the group of start.sh a closed terminal ends it too, also when it has made
    # the session and not yet said which.
    tmux_apart() { (set -m; tmux "$@" & set +m; wait $!); }
    remove_what_was_made() {
      trap '' INT TERM HUP
      if [ -n "$SESSION_MADE" ]; then
        tmux_apart if-shell -F -t "${SESSION_MADE#* }:" "#{==:#{pid} #{session_id},$SESSION_MADE}" \
          "kill-session -t '${SESSION_MADE#* }'" 2>/dev/null || true
      fi
      if [ -n "$NOTE_FOLDER" ]; then    # renamed first: a program that ends just now puts no new file into it
        mv "$NOTE_FOLDER" "$NOTE_FOLDER.old" && rm -rf "$NOTE_FOLDER.old"
      fi
      if [ -n "$SIGNAL_SENT" ]; then trap - "$SIGNAL_SENT"; kill -"$SIGNAL_SENT" $$; fi
    }
    # A signal is only noted, and ends the start before the answer: bash also runs a trap in the middle of $( ), when
    # the folder or the session is made and its name not yet known.
    SIGNAL_SENT=''
    trap remove_what_was_made EXIT
    for SIGNAL in INT TERM HUP; do trap "SIGNAL_SENT=$SIGNAL" "$SIGNAL"; done
    NOTE_FOLDER="$(trap '' INT TERM HUP; mktemp -d 2>/dev/null)" || true    # without one it starts all the same
    NOTE="${NOTE_FOLDER:+$NOTE_FOLDER/note}"
    SESSION_MADE="$(trap '' INT TERM HUP; tmux_apart new-session -d -P -F '#{pid} #{session_id}' -s "$NAME" \
      -c "${KIT//\#/##}" \
      "env DEVLOOP_WHY_PROGRAM_ENDED_FILE='${NOTE//\'/\'\\\'\'}' python3 '$KIT/bin/devloop' $COMMAND")"
    sleep 2 || true
    FOUND="$(tmux display-message -p -t "${SESSION_MADE#* }:" '#{pid} #{session_id} #{pane_dead}' 2>/dev/null)" || true
    trap '' INT TERM HUP
    [ -z "$SIGNAL_SENT" ] || exit 1
    if [ "$FOUND" != "$SESSION_MADE 0" ]; then
      echo "FAILED to start $NAME: run bin/devloop $COMMAND to see why"
      cat "$NOTE" 2>/dev/null || true
      exit 1
    fi
    SESSION_MADE=''     # it stays
    echo "STARTED $NAME"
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
