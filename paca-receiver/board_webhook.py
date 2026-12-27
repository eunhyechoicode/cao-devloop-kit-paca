"""The check of a webhook of Paca's official plugin paca-plugin-webhook (v0.2.1), and the board event that it makes.

The checks of a request, in this order: the method and the path, the size, X-Paca-Signature over the raw bytes,
then the JSON, the project and sent_at. Until the signature is right nothing of the body is read as anything, and
the sender is told only the status.

A board event names the event, the task's id and alias, who acted, and for a comment its id. It holds no text of a
person: a value that does not look like an id (id_or_none()) is None there, and so is one that the plugin does not know.
The body is only a reason to look, and the board is read from Paca. `actor_id` and `actor` are the two ids that the body
gives for who acted: a member's id for a comment, an account's id for the other events. The signed events that are
not used, and the plugin's test event, are answered with 200 and make no board event.

Seen in a trial with Paca v0.24.0: the signature, the keys of the body, the three events that are used, `user` as
the actor's type also for a service account, and no retry. Not seen there but read in the plugin's source, so
assumed here:
- sent_at is the UTC time of the delivery, like 2026-12-25T10:11:12.123456789Z, with none to nine decimals. The
  clocks of Paca and of this machine have to agree within max_age_seconds.
- webhook.test is signed and has the project's id and a sent_at like any event, but no task and no actor's id.
- An answer that is not 2xx is written to the delivery log as a failure, and the event is not sent again.
- A webhook that has no secret in Paca is sent without a signature. It is refused here.
- The body comes with a Content-Length, not in chunks.
"""
import json

from signed_request import check_signed_body, id_or_none, is_recent

BOARD_EVENT_NAMES = ('task.created', 'task.updated', 'task.comment.added')


def check_webhook(cfg, secret, path, headers, read):
    """(status, reason, board event or None) for one POST. The reason is for the log."""
    receiver = cfg['paca_receiver']
    if path != receiver['path']:
        return 404, 'another path', None
    status, reason, raw = check_signed_body(receiver, secret, 'X-Paca-Signature', headers, read)
    if status:
        return status, reason, None
    try:
        body = json.loads(raw)
        if body['project_id'] != cfg['paca']['project_id']:
            return 403, 'another project', None
        if not is_recent(body.get('sent_at'), receiver['max_age_seconds']):
            return 400, 'sent_at is missing, no time, or older than max_age_seconds', None
        event = id_or_none(body['event'])
        if event not in BOARD_EVENT_NAMES:
            return 200, f'{json.dumps(event)} is not used', None
        board_event = {'event': event, 'task_id': id_or_none(body['task_id']),
                       'task_alias': id_or_none(body['task_alias']), 'actor_id': id_or_none(body['actor_id']),
                       'actor': id_or_none(body['actor'].get('id'))}
        if event == 'task.comment.added':
            board_event['comment_id'] = id_or_none(body['data']['comment_id'])
    except (AttributeError, KeyError, TypeError, ValueError):
        return 400, 'signed, but not in the form that the plugin sends', None
    return 200, 'accepted', board_event
