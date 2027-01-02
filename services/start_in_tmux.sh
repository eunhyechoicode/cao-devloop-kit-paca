# Starts, shows and stops a program of services/ in its own detached tmux session. No person calls this file: the
# start.sh of each program reads it in with `source`, after it has set
#   COMMAND            what starts the program, after bin/devloop
#   STATE_FOLDER       its folder in state/
#   SESSION_SETTING    the setting that names its session
#   SESSION_VARIABLE   the environment variable that names it instead
# A stop leaves the empty file stopped_by_person in STATE_FOLDER until the next start, so that a program that a person
# stopped can be told from one that was killed or that crashed.
# Whether a program runs is told by its lock (shared/program_state.py), so a status is also right for one that runs as a
# systemd unit. Start and stop know only the tmux session.
set -euo pipefail
KIT="$(cd "$(dirname "$0")/../.." && pwd)"
NAME="${!SESSION_VARIABLE:-$(python3 "$KIT/bin/devloop" workplace get "$SESSION_SETTING")}"
if [ -z "$NAME" ]; then     # tmux takes another session for an empty name
  echo "NO_NAME $SESSION_SETTING follows from team.name, which is wrong: see bin/devloop workplace check"
  exit 1
fi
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
STOPPED_BY_PERSON="$KIT/state/$STATE_FOLDER/stopped_by_person"
case "${1:-start}" in
  start)
    rm -f "$STOPPED_BY_PERSON"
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
    case "$NOTE_FOLDER" in [!/]*) NOTE_FOLDER="$PWD/$NOTE_FOLDER" ;; esac     # the program runs in another folder
    NOTE="${NOTE_FOLDER:+$NOTE_FOLDER/note}"
    PROGRAM_PANE="$(trap '' INT TERM HUP; tmux_apart new-session -d -P -F '#{pid} #{session_id} #{pane_id}' \
      -s "$NAME" -c "${KIT//\#/##}" \
      "env DEVLOOP_WHY_PROGRAM_ENDED_FILE='${NOTE//\'/\'\\\'\'}' python3 '$KIT/bin/devloop' $COMMAND")"
    SESSION_MADE="${PROGRAM_PANE% *}"
    { sleep 2; } 2>/dev/null || true     # bash would say that a signal ended it, which waits on a paused terminal
    # For a pane that is gone tmux answers with another one of the session, so its id is asked for too.
    FOUND="$(tmux display-message -p -t "${SESSION_MADE#* }:.${PROGRAM_PANE##* }" \
      '#{pid} #{session_id} #{pane_id} #{pane_dead}' 2>/dev/null)" || true
    WHY="$(cat "$NOTE" 2>/dev/null)" || true
    [ -z "$SIGNAL_SENT" ] || exit 1
    # A signal also ends an answer that nobody takes, as on a paused terminal; words about that would wait there too.
    if [ "$FOUND" != "$PROGRAM_PANE 0" ]; then
      printf '%s\n' "FAILED to start $NAME: run bin/devloop $COMMAND to see why" ${WHY:+"$WHY"} 2>/dev/null
      exit 1
    fi
    echo "STARTED $NAME" 2>/dev/null
    SESSION_MADE=''     # it is answered, and the session stays
    # Nothing about the other program may change how this start ends, also when nobody reads it. bash itself prints the
    # line: a signal ends that, but not the wait for a program that prints it.
    trap '' PIPE
    OTHER="$(python3 "$KIT/bin/devloop" workplace programs 2>/dev/null | grep '^STOPPED ' \
      | grep -v " PROGRAM $STATE_FOLDER ")" || true
    if [ -n "$OTHER" ] && [ -z "$SIGNAL_SENT" ]; then echo "${OTHER#* }" 2>/dev/null || true; fi
    ;;
  status)
    PROGRAMS="$(python3 "$KIT/bin/devloop" workplace programs)"
    LINE="$(grep " PROGRAM $STATE_FOLDER " <<<"$PROGRAMS")" || LINE=STOPPED     # a receiver without its settings
    echo "${LINE%% *} $NAME"
    if [ "$LINE" != STOPPED ]; then echo "${LINE#* }"; fi
    tail -n 5 "$KIT/state/$STATE_FOLDER/log.md" 2>/dev/null || true
    ;;
  stop)
    if [ ! "$FOLDER" -ef "$KIT" ] || ! tmux kill-session -t "=$NAME" 2>/dev/null; then
      echo "NOT_RUNNING $NAME"
      exit 0
    fi
    mkdir -p "$KIT/state/$STATE_FOLDER"
    touch "$STOPPED_BY_PERSON"
    echo "STOPPED $NAME"     # last: when nobody reads it, it ends this script
    ;;
  *) echo "usage: $0 [start|status|stop]"; exit 2 ;;
esac
