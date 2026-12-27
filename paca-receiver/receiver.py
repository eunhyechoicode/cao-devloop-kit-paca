#!/usr/bin/env python3
"""paca-receiver: takes the webhooks of Paca's official plugin paca-plugin-webhook (v0.2.1) over HTTPS, and signed
requests to start a draft.

  receiver.py     listen until it is stopped (start.sh and systemd run this)

It refuses everything else, answers a webhook at once, and puts each accepted event as a hint in a
queue. One worker empties it, and it alone reads the board and tells the conductor of the next Story, an answer
or a stop (handover.py): after a hint, at the start, when a Story on this machine ended (it looks at the records
every TICK seconds), when the clearing before a Story can take its next step (it looks at that as often), and every
read_interval_seconds, because a hint can get lost. All hints that wait lead to one
read. One that comes during a read leads to one more: it may be about something that this read did not see.

The settings are `paca_receiver` and `paca` in workplace.json. Without all of them, or without a secret in the
secret file (mode 0600), it does not start. The secret is the file's bytes without the space around them: the
plugin takes any text, and its form cuts that space too.

The checks of a request, in this order: the method and the path, the size, X-Paca-Signature over the raw bytes,
then the JSON, the project and sent_at. Until the signature is right nothing of the body is read as anything, and
the sender is told only the status.

A hint names the event, the task's id and alias, who acted, and for a comment its id. It holds no text of a
person: a value that does not look like an id (plain()) is None there, and so is one that the plugin does not know.
The body is only a hint, and the board is read from Paca. `actor_id` and `actor` are the two ids that the body
gives for who acted: a member's id for a comment, an account's id for the other events. The signed events that are
not used, and the plugin's test event, are answered with 200 and make no hint.

When WAITING hints wait, the next one is answered with 503 and is lost; the plugin's delivery log then shows it.

A request to start a draft goes to the webhook's path with /start behind it. That path exists only when
paca_receiver.start_secret_file names a file (mode 0600) with a secret that is neither the webhook's nor the
conductor's key. It is a POST of just {"key": "DEV-8", "sent_at": "2026-12-25T10:11:12Z"} with the header
X-Devloop-Signature: sha256=<the HMAC-SHA256 of the raw body in hex>; sent_at is UTC, with or without decimals, and at
most max_age_seconds from now, either way. The request itself does the work (start_draft.py), not the worker, which can
be busy for minutes. The answer is 200 with the JSON of start(), or 409 when this very request was accepted before
(starts.json holds it until its time has run out). With any other status it has started nothing.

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
import argparse
import hashlib
import hmac
import json
import os
import queue
import re
import socket
import ssl
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
from alerts import Store, utcnow  # noqa: E402
from paca_api import PacaError, read_private  # noqa: E402
from story_store import open_stories  # noqa: E402
from workplace import load, paca_problems, receiver_problems, require_valid  # noqa: E402
from handover import goes_on, look  # noqa: E402
from start_draft import start  # noqa: E402

EVENTS = ('task.created', 'task.updated', 'task.comment.added')
SECONDS = 10     # for one connection, from the handshake to the answer
WAITING = 100    # hints that may wait for the worker
TICK = 5         # seconds between two looks at the records of this machine
SEEN = threading.Lock()   # for starts.json


def signed_body(receiver, secret, header, headers, read):
    """(0, '', the raw body), or (status, reason, None) when it is refused. `read(n)` gives n bytes of the body; it is
    not called before the size is known to be allowed."""
    length = headers.get('Content-Length', '')
    if not re.fullmatch(r'[0-9]{1,12}', length):
        return 411, 'no usable Content-Length', None
    if int(length) > receiver['max_body_bytes']:
        return 413, 'the body is over max_body_bytes', None
    raw = read(int(length))
    signature = 'sha256=' + hmac.new(secret, raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature.encode(), headers.get(header, '').encode()):
        return 401, 'a missing or wrong signature', None
    return 0, '', raw


def decide(cfg, secret, path, headers, read):
    """(status, reason, hint or None) for one POST. The reason is for the log."""
    receiver = cfg['paca_receiver']
    if path != receiver['path']:
        return 404, 'another path', None
    status, reason, raw = signed_body(receiver, secret, 'X-Paca-Signature', headers, read)
    if status:
        return status, reason, None
    try:
        body = json.loads(raw)
        if body['project_id'] != cfg['paca']['project_id']:
            return 403, 'another project', None
        if not fresh(body.get('sent_at'), receiver['max_age_seconds']):
            return 400, 'sent_at is missing, no time, or older than max_age_seconds', None
        event = plain(body['event'])
        if event not in EVENTS:
            return 200, f'{json.dumps(event)} is not used', None
        hint = {'event': event, 'task_id': plain(body['task_id']), 'task_alias': plain(body['task_alias']),
                'actor_id': plain(body['actor_id']), 'actor': plain(body['actor'].get('id'))}
        if event == 'task.comment.added':
            hint['comment_id'] = plain(body['data']['comment_id'])
    except (AttributeError, KeyError, TypeError, ValueError):
        return 400, 'signed, but not in the form that the plugin sends', None
    return 200, 'accepted', hint


def start_path(receiver):
    return receiver['path'].rstrip('/') + '/start'


def decide_start(cfg, store, secret, headers, read):
    """(status, reason, the draft's key or None) for one POST to start_path(). With a key it is accepted, just once."""
    receiver = cfg['paca_receiver']
    status, reason, raw = signed_body(receiver, secret, 'X-Devloop-Signature', headers, read)
    if status:
        return status, reason, None
    try:
        body = json.loads(raw)
        if set(body) != {'key', 'sent_at'} or not re.fullmatch(r'[A-Z0-9]{1,10}-[1-9][0-9]{0,8}', body['key']):
            raise ValueError
    except (TypeError, ValueError):
        return 400, 'signed, but not just a key and a time', None
    seconds = receiver['max_age_seconds']
    if not fresh(body['sent_at'], seconds, seconds):
        return 400, 'sent_at is no time, or further than max_age_seconds from now', None
    digest = hashlib.sha256(raw).hexdigest()
    with SEEN:
        try:
            with open(store.path('starts.json')) as fh:
                seen = json.load(fh)
        except FileNotFoundError:
            seen = {}
        except (OSError, ValueError) as exc:    # not empty: a request in it would be accepted again
            return 503, f"the request for {body['key']}: starts.json cannot be read: {type(exc).__name__}", None
        if digest in seen:
            return 409, f"this request for {body['key']} was accepted before", None
        seen = {old: at for old, at in seen.items() if fresh(at, seconds, seconds)}
        try:
            store.write('starts.json', dict(seen, **{digest: body['sent_at']}))
        except OSError as exc:      # it could come again, so it is not accepted
            return 503, f"the request for {body['key']} cannot be kept: {exc.strerror}", None
    return 200, 'accepted', body['key']


def plain(value):
    """`value` if it has the form of an id, an alias or an event's name, else None."""
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', value) else None


def fresh(sent_at, seconds, ahead=float('inf')):
    """Is this time at most `seconds` old, and at most `ahead` seconds in the future?"""
    try:   # without the decimals: Python 3.10 does not read nine of them
        sent = datetime.strptime(re.sub(r'\.[0-9]+Z$', 'Z', sent_at), '%Y-%m-%dT%H:%M:%S%z')
    except (TypeError, ValueError):
        return False
    return -ahead <= (utcnow() - sent).total_seconds() <= seconds


def log(store, line):
    """A log that cannot be written, as on a full disk, must not end the worker or an answer."""
    try:
        store.log(line)
    except OSError as exc:
        print(f'{line} (not in the log: {exc.strerror})', file=sys.stderr)


def take(store, hints):
    """Waits up to TICK seconds for a hint and takes all that wait then. Was there one?"""
    found = False
    try:
        hint = hints.get(timeout=TICK)
        while True:
            found = True
            log(store, f'hint {json.dumps(hint)}')
            hint = hints.get_nowait()
    except queue.Empty:
        return found


def worker(cfg, store, hints):
    """The one place that reads the board."""
    running, due, waits = set(), None, None
    while True:
        try:
            hinted, still = take(store, hints), set(open_stories(cfg))
            ended, running = running - still, still
            why = ('the start' if due is None else f"the end of {', '.join(sorted(ended))}" if ended
                   else 'a hint' if hinted else 'the interval' if time.monotonic() >= due
                   else 'the clearing goes on' if waits and goes_on(cfg, waits) else '')
            if why:
                log(store, f'the board is read: {why}')
                due = time.monotonic() + cfg['paca_receiver']['read_interval_seconds']
                waits = look(cfg, store)
        except Exception as exc:  # noqa: BLE001 - one bad read must not end the worker
            log(store, f'the worker goes on after an error: {exc!r}')


class Handler(BaseHTTPRequestHandler):
    def handle(self):
        self.answer_by = time.monotonic() + SECONDS - 2
        limit = threading.Timer(SECONDS, self.hang_up)
        limit.daemon = True
        limit.start()
        try:
            self.connection.do_handshake()   # here and not in accept(), where one client would hold all others
            super().handle()
        except OSError as exc:   # also what ssl raises
            log(self.server.store, f'a connection failed: {exc}')
        finally:
            limit.cancel()

    def hang_up(self):
        log(self.server.store, f'a connection was cut after {SECONDS} seconds')
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:   # the client was faster
            pass

    def do_POST(self):
        if self.server.start_secret and self.path == start_path(self.server.cfg['paca_receiver']):
            return self.start_draft()
        status, reason, hint = decide(self.server.cfg, self.server.secret, self.path, self.headers, self.rfile.read)
        if hint:
            try:
                self.server.hints.put_nowait(hint)
            except queue.Full:
                status, reason = 503, f'{WAITING} hints wait already, this one is lost: {json.dumps(hint)}'
        self.answer(status, reason)

    def start_draft(self):
        cfg, store = self.server.cfg, self.server.store
        status, reason, key = decide_start(cfg, store, self.server.start_secret, self.headers, self.rfile.read)
        text = ''
        if key:
            text = json.dumps(start(cfg, key, 'chat', self.answer_by - time.monotonic(), lambda line: log(store, line)))
            reason = f'{key} by chat: {text}'
        self.answer(status, reason, text.encode())

    def answer(self, status, reason, body=b''):
        self.send_response(status)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        log(self.server.store, f'{status} {reason}')

    def send_error(self, code, message=None, explain=None):
        """http.server's own refusals: another method, or no HTTP. Its page and its log would repeat the request."""
        self.answer(code, 'not a POST request')

    def log_message(self, *args):
        pass


def read_secret(receiver, name='secret_file'):
    secret = read_private(receiver[name])
    if not secret:
        raise PacaError(0, f'{receiver[name]} is empty')
    return secret


def read_start_secret(cfg):
    """None without the setting: then there is no path to start a draft."""
    receiver = cfg['paca_receiver']
    if not receiver.get('start_secret_file'):
        return None
    secret = read_secret(receiver, 'start_secret_file')
    if secret in (read_secret(receiver), read_private(cfg['paca']['key_file'])):
        raise PacaError(0, "paca_receiver.start_secret_file needs a secret of its own, not the webhook's and not the "
                           "conductor's key")
    return secret


def tls(receiver):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(receiver['cert_file'], receiver['key_file'])
    except OSError as exc:
        raise OSError(f'paca_receiver.cert_file and key_file: {exc}') from None
    return context


class Receiver(ThreadingHTTPServer):
    def __init__(self, cfg, store):
        receiver = cfg['paca_receiver']
        self.cfg, self.store, self.hints = cfg, store, queue.Queue(WAITING)
        self.secret, self.start_secret, context = read_secret(receiver), read_start_secret(cfg), tls(receiver)
        super().__init__((receiver['address'], receiver['port']), Handler)
        self.socket = context.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
        threading.Thread(target=worker, args=(cfg, store, self.hints), daemon=True).start()


def main():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    cfg = load()
    require_valid(cfg)
    unfinished = receiver_problems(cfg)[1] + paca_problems(cfg)[1]
    if unfinished:
        sys.exit(f"the receiver does not start: {'; '.join(unfinished)}")
    store = Store(cfg, 'paca-receiver')
    try:
        server = Receiver(cfg, store)
    except (PacaError, OSError) as exc:
        sys.exit(f'the receiver does not start: {exc}')
    log(store, 'paca-receiver started')
    server.serve_forever()


if __name__ == '__main__':
    main()
