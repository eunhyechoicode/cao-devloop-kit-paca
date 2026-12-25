#!/usr/bin/env python3
"""paca-receiver: takes the webhooks of Paca's official plugin paca-plugin-webhook (v0.2.1) over HTTPS.

  receiver.py     listen until it is stopped (start.sh and systemd run this)

It refuses everything that is not such a webhook, answers at once, and puts each accepted event as a hint in a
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

EVENTS = ('task.created', 'task.updated', 'task.comment.added')
SECONDS = 10     # for one connection, from the handshake to the answer
WAITING = 100    # hints that may wait for the worker
TICK = 5         # seconds between two looks at the records of this machine


def decide(cfg, secret, path, headers, read):
    """(status, reason, hint or None) for one POST. The reason is for the log. `read(n)` gives n bytes of the body;
    it is not called before the size is known to be allowed."""
    receiver = cfg['paca_receiver']
    if path != receiver['path']:
        return 404, 'another path', None
    length = headers.get('Content-Length', '')
    if not re.fullmatch(r'[0-9]{1,12}', length):
        return 411, 'no usable Content-Length', None
    if int(length) > receiver['max_body_bytes']:
        return 413, 'the body is over max_body_bytes', None
    raw = read(int(length))
    signature = 'sha256=' + hmac.new(secret, raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature.encode(), headers.get('X-Paca-Signature', '').encode()):
        return 401, 'a missing or wrong signature', None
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


def plain(value):
    """`value` if it has the form of an id, an alias or an event's name, else None."""
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', value) else None


def fresh(sent_at, seconds):
    try:   # without the decimals: Python 3.10 does not read nine of them
        sent = datetime.strptime(re.sub(r'\.[0-9]+Z$', 'Z', sent_at), '%Y-%m-%dT%H:%M:%S%z')
    except (TypeError, ValueError):
        return False
    return (utcnow() - sent).total_seconds() <= seconds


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
        status, reason, hint = decide(self.server.cfg, self.server.secret, self.path, self.headers, self.rfile.read)
        if hint:
            try:
                self.server.hints.put_nowait(hint)
            except queue.Full:
                status, reason = 503, f'{WAITING} hints wait already, this one is lost: {json.dumps(hint)}'
        self.answer(status, reason)

    def answer(self, status, reason):
        self.send_response(status)
        self.send_header('Content-Length', '0')
        self.end_headers()
        log(self.server.store, f'{status} {reason}')

    def send_error(self, code, message=None, explain=None):
        """http.server's own refusals: another method, or no HTTP. Its page and its log would repeat the request."""
        self.answer(code, 'not a POST request')

    def log_message(self, *args):
        pass


def read_secret(receiver):
    secret = read_private(receiver['secret_file'])
    if not secret:
        raise PacaError(0, f"{receiver['secret_file']} is empty")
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
        self.secret, context = read_secret(receiver), tls(receiver)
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
