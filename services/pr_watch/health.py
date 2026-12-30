"""Pure agent-health rules for devloop-pr-watch. No I/O: the caller passes what it read from CAO.

  evaluate(...) -> (findings, snapshots)

A finding is a dict: {role, terminal, kind, detail, route}. `route` is the conductor's role for a worker
and 'user' for the conductor itself (the conductor cannot be asked to fix itself).

Kinds and when they fire (thresholds come from workplace.toml "watch"):
  gone              the role's terminal is not in the session any more        at once
  waiting_user      status waiting_user_answer (a prompt only a human can answer) at once
  error             status error                                               at once
  delivery_stuck    a message to it is still pending while it sits idle        idle_no_report
  idle_no_report    a worker is idle/completed, the conductor's last request
                    to it has no reply yet                                      idle_no_report
  idle_no_action    the conductor is idle/completed, a message reached it and
                    it neither dispatched nor recorded an ack since             idle_no_report
  processing_stall  status processing, but its output has not changed          processing_stall
  status_unknown    status unknown for longer than the stall limit             processing_stall
"""
from datetime import datetime, timezone

from shared.cao.api import READY, TerminalStatus
from shared.team.roles import TeamRole


def parse_ts(value):
    if not value:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc)
    text = str(value).strip().replace('Z', '+00:00')
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def newest(messages, status=None):
    """Newest created_at among messages (optionally of one status)."""
    best = None
    for m in messages or []:
        if status and m.get('status') != status:
            continue
        at = parse_ts(m.get('created_at'))
        if at and (best is None or at > best):
            best = at
    return best


def first_line(messages, status='delivered'):
    for m in sorted(messages or [], key=lambda m: str(m.get('created_at')), reverse=True):
        if status is None or m.get('status') == status:
            return (m.get('message') or '').strip().splitlines()[0][:120] if m.get('message') else ''
    return ''


def minutes(delta):
    return int(delta.total_seconds() // 60)


def snapshot_of(term, prev, now):
    """What the next look needs of a terminal. `since` is when its output or its status changed last."""
    gen, terminal_status = term.get('output_generation'), term.get('status') or TerminalStatus.UNKNOWN
    same = prev.get('gen') == gen and prev.get('status') == terminal_status and prev.get('since')
    since = parse_ts(prev['since']) if same else now
    return {'gen': gen, 'status': terminal_status, 'since': since.isoformat()}


def find_stall(terminal_status, unchanged, limits):
    """For a terminal that is processing, or whose status is unknown, for `unchanged` by now."""
    if unchanged.total_seconds() < limits['processing_stall_seconds']:
        return None
    if terminal_status == TerminalStatus.PROCESSING:
        return 'processing_stall', f'processing with no output change for {minutes(unchanged)} min'
    return 'status_unknown', f'status unknown for {minutes(unchanged)} min'


def find_stuck_delivery(term, received, now, limits):
    pending = [at for m in received if m.get('status') == 'pending' and (at := parse_ts(m.get('created_at')))]
    if not pending:
        return None
    waited = now - min(pending)
    if waited.total_seconds() < limits['idle_no_report_seconds']:
        return None
    return 'delivery_stuck', f"a message has waited {minutes(waited)} min undelivered while it is {term['status']}"


def quiet_time(message_at, answer_at, term, now, limits):
    """How long an agent has done nothing about a message that it got. None when it answered, or not for long enough."""
    if not message_at or (answer_at and answer_at >= message_at):
        return None
    quiet = now - max(filter(None, (message_at, parse_ts(term.get('last_active')))))
    return quiet if quiet.total_seconds() >= limits['idle_no_report_seconds'] else None


def find_message_without_action(term, received, sent, last_action, now, limits):
    """For the conductor: it acts when it writes to a worker or with `devloop story`."""
    acted_at = max(filter(None, (newest(sent, 'delivered'), last_action)), default=None)
    quiet = quiet_time(newest(received, 'delivered'), acted_at, term, now, limits)
    if quiet is None:
        return None
    return 'idle_no_action', (f"{term['status']} for {minutes(quiet)} min after a message it has not acted on: "
                              f'"{first_line(received)}"')


def find_request_without_report(term, requests, reports, now, limits):
    """For a worker: `requests` are what the conductor sent it, `reports` what it sent the conductor."""
    quiet = quiet_time(newest(requests, 'delivered'), newest(reports), term, now, limits)
    if quiet is None:
        return None
    return 'idle_no_report', (f"{term['status']} for {minutes(quiet)} min without reporting on: "
                              f'"{first_line(requests)}"')


def evaluate(roles, terminals, inbox_to, inbox_from_role, last_action, snapshots, now, limits,
             conductor_role=TeamRole.CONDUCTOR):
    """
    roles:            {role: terminal_id}
    terminals:        {terminal_id: terminal JSON from GET /terminals/<id>, or None when gone}
    inbox_to:         {role: messages received by that role (from anyone)}
    inbox_from_role:  {role: messages the conductor received from that worker}
    last_action:      datetime of the conductor's last `devloop story` write, or None
    snapshots:        {role: {'gen': ..., 'since': iso, 'status': ...}} from the previous look
    now:              aware datetime
    limits:           {'idle_no_report_seconds', 'processing_stall_seconds'}
    """
    conductor_id = roles.get(conductor_role)
    new_snaps = {role: snapshot_of(terminals[tid], snapshots.get(role) or {}, now)
                 for role, tid in roles.items() if terminals.get(tid) is not None}

    def find_problem(role, tid):
        """(kind, detail) of the first thing that is wrong with this agent, or None."""
        if role not in new_snaps:
            return 'gone', f'terminal {tid} is no longer in the session'
        term, received = terminals[tid], inbox_to.get(role) or []
        terminal_status, since = new_snaps[role]['status'], parse_ts(new_snaps[role]['since'])
        if terminal_status == TerminalStatus.WAITING_USER_ANSWER:
            return 'waiting_user', 'it shows a prompt that only a human can answer'
        if terminal_status == TerminalStatus.ERROR:
            return 'error', 'CAO reports status error'
        if terminal_status in (TerminalStatus.PROCESSING, TerminalStatus.UNKNOWN):
            return find_stall(terminal_status, now - since, limits)
        if terminal_status not in READY:
            return None
        if stuck := find_stuck_delivery(term, received, now, limits):
            return stuck
        if role == conductor_role:
            sent = [m for worker in roles if worker != conductor_role
                    for m in inbox_to.get(worker) or [] if m.get('sender_id') == tid]
            return find_message_without_action(term, received, sent, last_action, now, limits)
        requests = [m for m in received if m.get('sender_id') == conductor_id]
        return find_request_without_report(term, requests, inbox_from_role.get(role), now, limits)

    findings = []
    for role, tid in roles.items():
        if problem := find_problem(role, tid):
            kind, detail = problem
            findings.append({'role': role, 'terminal': tid, 'kind': kind, 'detail': detail,
                             'route': 'user' if role == conductor_role else conductor_role})
    return findings, new_snaps
