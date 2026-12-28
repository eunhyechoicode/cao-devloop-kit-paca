"""Pure agent-health rules for pr-watch. No I/O: the caller passes what it read from CAO.

  evaluate(...) -> (findings, snapshots)

A finding is a dict: {role, terminal, kind, detail, route}. `route` is 'conductor' for a worker
and 'user' for the conductor itself (the conductor cannot be asked to fix itself).

Kinds and when they fire (thresholds come from workplace.json "watch"):
  gone              the role's terminal is not in the session any more        at once
  waiting_user      status waiting_user_answer (a prompt only a human can answer) at once
  error             status error                                               at once
  delivery_stuck    a message to it is still pending while it sits idle        idle_no_report
  idle_no_report    a worker is idle/completed, the conductor's last request
                    to it has no reply yet                                      idle_no_report (10 min)
  idle_no_action    the conductor is idle/completed, a message reached it and
                    it neither dispatched nor recorded an ack since             idle_no_report (10 min)
  processing_stall  status processing, but its output has not changed          processing_stall (15 min)
  status_unknown    status unknown for longer than the stall limit             processing_stall
"""
from datetime import datetime, timezone

from shared.cao.api import READY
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


def evaluate(roles, terminals, inbox_to, inbox_from_role, last_action, snapshots, now, limits,
             conductor_role=TeamRole.CONDUCTOR):
    """
    roles:            {role: terminal_id}
    terminals:        {terminal_id: terminal JSON from GET /terminals/<id>, or None when gone}
    inbox_to:         {role: messages received by that role (from anyone)}
    inbox_from_role:  {role: messages the conductor received from that worker}
    last_action:      datetime of the conductor's last `devloop story` write, or None
    snapshots:        {role: {'gen': ..., 'since': iso, 'status': ...}} from the previous tick
    now:              aware datetime
    limits:           {'idle_no_report_seconds', 'processing_stall_seconds'}
    """
    idle_limit = limits.get('idle_no_report_seconds', 600)
    stall_limit = limits.get('processing_stall_seconds', 900)
    conductor_id = roles.get(conductor_role)
    findings, new_snaps = [], {}

    def add(role, kind, detail):
        findings.append({'role': role, 'terminal': roles.get(role), 'kind': kind, 'detail': detail,
                         'route': 'user' if role == conductor_role else 'conductor'})

    for role, tid in roles.items():
        term = terminals.get(tid)
        if term is None:
            add(role, 'gone', f'terminal {tid} is no longer in the session')
            continue
        status = term.get('status') or 'unknown'
        gen = term.get('output_generation')
        last_active = parse_ts(term.get('last_active'))

        prev = snapshots.get(role) or {}
        if prev.get('gen') == gen and prev.get('status') == status and prev.get('since'):
            since = parse_ts(prev['since'])
        else:
            since = now
        new_snaps[role] = {'gen': gen, 'status': status, 'since': since.isoformat()}

        if status == 'waiting_user_answer':
            add(role, 'waiting_user', 'it shows a prompt that only a human can answer')
            continue
        if status == 'error':
            add(role, 'error', 'CAO reports status error')
            continue
        if status == 'processing':
            if (now - since).total_seconds() >= stall_limit:
                add(role, 'processing_stall', f'processing with no output change for {minutes(now - since)} min')
            continue
        if status == 'unknown':
            if (now - since).total_seconds() >= stall_limit:
                add(role, 'status_unknown', f'status unknown for {minutes(now - since)} min')
            continue
        if status not in READY:
            continue

        received = inbox_to.get(role) or []
        pending_at = None
        for m in received:
            if m.get('status') == 'pending':
                at = parse_ts(m.get('created_at'))
                if at and (pending_at is None or at < pending_at):
                    pending_at = at
        if pending_at and (now - pending_at).total_seconds() >= idle_limit:
            add(role, 'delivery_stuck', f'a message has waited {minutes(now - pending_at)} min undelivered while it is {status}')
            continue

        if role == conductor_role:
            t_in = newest(received, 'delivered')
            outs = [newest([m for m in inbox_to.get(r) or [] if m.get('sender_id') == tid], 'delivered')
                    for r in roles if r != conductor_role]
            outs = [x for x in outs + [last_action] if x]
            t_out = max(outs) if outs else None
            if t_in and (t_out is None or t_in > t_out):
                quiet = max(x for x in (t_in, last_active) if x)
                if (now - quiet).total_seconds() >= idle_limit:
                    add(role, 'idle_no_action',
                        f'{status} for {minutes(now - quiet)} min after a message it has not acted on: '
                        f'"{first_line(received)}"')
        else:
            requests = [m for m in received if m.get('sender_id') == conductor_id]
            t_req = newest(requests, 'delivered')
            t_rep = newest(inbox_from_role.get(role) or [])
            if t_req and (t_rep is None or t_req > t_rep):
                quiet = max(x for x in (t_req, last_active) if x)
                if (now - quiet).total_seconds() >= idle_limit:
                    add(role, 'idle_no_report',
                        f'{status} for {minutes(now - quiet)} min without reporting on: "{first_line(requests)}"')
    return findings, new_snaps
