#!/usr/bin/env python3
"""paca-receiver: takes the webhooks of Paca's official plugin paca-plugin-webhook (v0.2.1) over HTTPS, and signed
requests to start a draft.

  receiver.py     listen until it is stopped (start.sh and systemd run this)

The server gives each connection to request_handler.py, which has a webhook checked by board_webhook.py and a request to
start a draft by start_draft.py. The board reader (board_reader.py) runs beside the server and has handover.py read the
board. The queue `board_events` connects the two: the request handler puts events in, the board reader takes them out.

The settings are `paca_receiver` and `paca` in workplace.json. Without all of them, or without a secret in the
secret file (mode 0600), it does not start.
"""
import argparse
import os
import queue
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
from shared.store import Store  # noqa: E402
from shared.paca.api import PacaError  # noqa: E402
from workplace import load, paca_problems, receiver_problems, require_valid  # noqa: E402
from board_reader import start_board_reader  # noqa: E402
from receiver_log import write_log  # noqa: E402
from request_handler import IncomingRequestHandler, tls_context  # noqa: E402
from signed_request import read_secret  # noqa: E402
from start_draft import read_start_secret, start_path  # noqa: E402

MAX_WAITING_EVENTS = 100    # board events that may wait for the board reader


class IncomingRequestServer(ThreadingHTTPServer):
    def __init__(self, cfg, store, board_events):
        receiver = cfg['paca_receiver']
        self.cfg, self.store, self.board_events = cfg, store, board_events
        self.webhook_path, self.start_path = receiver['path'], start_path(receiver)
        self.webhook_secret, self.start_secret = read_secret(receiver), read_start_secret(cfg)
        context = tls_context(receiver)
        super().__init__((receiver['address'], receiver['port']), IncomingRequestHandler)
        self.socket = context.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)


def load_checked_settings():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    cfg = load()
    require_valid(cfg)
    unfinished = receiver_problems(cfg)[1] + paca_problems(cfg)[1]
    if unfinished:
        sys.exit(f"the receiver does not start: {'; '.join(unfinished)}")
    return cfg


def main():
    cfg = load_checked_settings()
    store = Store(cfg, 'paca-receiver')
    # An event only means "read the board again". Its content is not trusted.
    board_events = queue.Queue(MAX_WAITING_EVENTS)
    try:
        server = IncomingRequestServer(cfg, store, board_events)    # puts events in
    except (PacaError, OSError) as exc:
        sys.exit(f'the receiver does not start: {exc}')
    start_board_reader(cfg, store, board_events)    # takes events out
    write_log(store, 'paca-receiver started')
    server.serve_forever()


if __name__ == '__main__':
    main()
