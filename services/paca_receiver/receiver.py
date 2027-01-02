#!/usr/bin/env python3
"""devloop-paca-receiver: takes the webhooks of Paca's official plugin paca-plugin-webhook (v0.2.1) over HTTPS, and
signed requests to start a draft.

  devloop paca_receiver     listen until it is stopped (start.sh and systemd run this)

The server gives each connection to request_handler.py, which has a webhook checked by board_webhook.py and a request to
start a draft by start_draft.py. Two threads run beside the server, each with a queue into which the request handler
puts events. The board reader (board_reader.py) takes them out of `board_events` and has handover.py read the board. The
comment reader (comment_reader.py) takes those of new comments out of `new_comments` and starts the drafts that they ask
for, also while the board reader is busy; then it puts an event into `board_events` itself.

The settings are `paca_receiver` and `paca` in workplace.toml. Without all of them, or without a secret in the
secret file (mode 0600), it does not start. The board reader reads them again at each of its turns, and a request works
with what it read last. The address, the port, the paths, the certificate and the secrets stay as at the start.

It holds its lock as long as it runs (shared/program_state.py), so a second one ends at once.
"""
import argparse
import queue
import sys
from http.server import ThreadingHTTPServer

from shared.reread_settings import SettingsReader
from shared.store import Store
from shared.paca.api import PacaError
from shared.program_state import PACA_RECEIVER, begin_to_run
from shared.settings import load
from shared.settings_check import check_paca, check_receiver, check_settings, require_valid
from shared.why_program_ended import note_why_program_ended
from services.paca_receiver.board_reader import start_board_reader
from services.paca_receiver.comment_reader import start_comment_reader
from services.paca_receiver.receiver_log import write_log
from services.paca_receiver.request_handler import IncomingRequestHandler, tls_context
from services.paca_receiver.signed_request import read_secret
from services.paca_receiver.start_draft import read_start_secret, start_path

MAX_WAITING_EVENTS = 100    # board events that may wait for the board reader; one read answers them all
MAX_WAITING_COMMENTS = 100  # new comments that may wait for the comment reader, which handles one after the other


class IncomingRequestServer(ThreadingHTTPServer):
    def __init__(self, settings_reader, store, board_events, new_comments):
        cfg = settings_reader.last_good
        receiver = cfg['paca_receiver']
        self.settings_reader, self.store = settings_reader, store
        self.board_events, self.new_comments = board_events, new_comments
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
    store = Store(cfg, PACA_RECEIVER.name)
    lock = begin_to_run(store, PACA_RECEIVER)  # noqa: F841 - it is held until the program ends
    settings_reader = SettingsReader(cfg, store, why_receiver_cannot_start)
    # An event only means "read the board again", or "read this comment". Its content is not trusted.
    board_events, new_comments = queue.Queue(MAX_WAITING_EVENTS), queue.Queue(MAX_WAITING_COMMENTS)
    try:
        server = IncomingRequestServer(settings_reader, store, board_events, new_comments)    # puts events in
    except (PacaError, OSError) as exc:
        sys.exit(f'the receiver does not start: {exc}')
    start_board_reader(settings_reader, store, board_events)    # takes events out
    start_comment_reader(settings_reader, store, new_comments, board_events)
    write_log(store, 'devloop-paca-receiver started')
    server.serve_forever()
