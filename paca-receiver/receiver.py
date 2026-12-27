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
secret file (mode 0600), it does not start.

When WAITING hints wait, the next one is answered with 503 and is lost; the plugin's delivery log then shows it.
"""
import argparse
import json
import os
import queue
import socket
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
from alerts import Store  # noqa: E402
from paca_api import PacaError  # noqa: E402
from story_store import open_stories  # noqa: E402
from workplace import load, paca_problems, receiver_problems, require_valid  # noqa: E402
from board_webhook import check_webhook as decide  # noqa: E402
from handover import goes_on, look  # noqa: E402
from receiver_log import write_log as log  # noqa: E402
from signed_request import read_secret  # noqa: E402
from start_draft import check_start_request as decide_start, read_start_secret, start  # noqa: E402

SECONDS = 10     # for one connection, from the handshake to the answer
WAITING = 100    # hints that may wait for the worker
TICK = 5         # seconds between two looks at the records of this machine


def start_path(receiver):
    return receiver['path'].rstrip('/') + '/start'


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
