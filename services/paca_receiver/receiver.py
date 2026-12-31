#!/usr/bin/env python3
"""devloop-paca-receiver: takes the webhooks of Paca's official plugin paca-plugin-webhook (v0.2.1) over HTTPS, and
signed requests to start a draft.

  devloop paca_receiver     listen until it is stopped (start.sh and systemd run this)

The server gives each connection to request_handler.py, which has a webhook checked by board_webhook.py and a request to
start a draft by start_draft.py. The board reader (board_reader.py) runs beside the server and has handover.py read the
board, after start_by_comment.py has started the drafts that new comments ask for. The queue `board_events` connects the
two: the request handler puts events in, the board reader takes them out.

The settings are `paca_receiver` and `paca` in workplace.toml. Without all of them, or without a secret in the
secret file (mode 0600), it does not start. The board reader reads them again at each of its turns, and a request works
with what it read last. The address, the port, the paths, the certificate and the secrets stay as at the start.
"""
import argparse
import queue
import sys
from http.server import ThreadingHTTPServer

from shared.reread_settings import SettingsReader
from shared.store import Store
from shared.paca.api import PacaError
from shared.settings import load
from shared.settings_check import check_paca, check_receiver, check_settings, require_valid
from shared.why_program_ended import note_why_program_ended
from services.paca_receiver.board_reader import start_board_reader
from services.paca_receiver.receiver_log import write_log
from services.paca_receiver.request_handler import IncomingRequestHandler, tls_context
from services.paca_receiver.signed_request import read_secret
from services.paca_receiver.start_draft import read_start_secret, start_path

MAX_WAITING_EVENTS = 100    # board events that may wait for the board reader; one read answers them all


class IncomingRequestServer(ThreadingHTTPServer):
    def __init__(self, settings_reader, store, board_events):
        cfg = settings_reader.last_good
        receiver = cfg['paca_receiver']
        self.settings_reader, self.store, self.board_events = settings_reader, store, board_events
        self.webhook_path, self.start_path = receiver['path'], start_path(receiver)
        self.webhook_secret, self.start_secret = read_secret(receiver), read_start_secret(cfg)
        context = tls_context(receiver)
        super().__init__((receiver['address'], receiver['port']), IncomingRequestHandler)
        self.socket = context.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)


def why_receiver_cannot_start(cfg):
    """The lines that say what is wrong with these settings, or else which are not filled in yet. The same holds for
    settings that are read again while it runs."""
    return check_settings(cfg)[0] or check_receiver(cfg)[1] + check_paca(cfg)[1]


def load_checked_settings():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    cfg = load()
    require_valid(cfg)
    if unfinished := why_receiver_cannot_start(cfg):    # nothing is wrong, or require_valid() had ended it
        sys.exit(f"the receiver does not start: {'; '.join(unfinished)}")
    return cfg


@note_why_program_ended
def main():
    cfg = load_checked_settings()
    store = Store(cfg, 'devloop-paca-receiver')
    settings_reader = SettingsReader(cfg, store, why_receiver_cannot_start)
    # An event only means "read the board again", and a new comment before it. Its content is not trusted.
    board_events = queue.Queue(MAX_WAITING_EVENTS)
    try:
        server = IncomingRequestServer(settings_reader, store, board_events)    # puts events in
    except (PacaError, OSError) as exc:
        sys.exit(f'the receiver does not start: {exc}')
    start_board_reader(settings_reader, store, board_events)    # takes events out
    write_log(store, 'devloop-paca-receiver started')
    server.serve_forever()
