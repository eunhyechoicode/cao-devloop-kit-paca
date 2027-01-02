"""What the receiver does with one request, from the handshake to the reply. Library only.

It takes a webhook or a request to start a draft and refuses everything else, answers a webhook at once, and puts each
accepted event as a board event in the queue of the board reader. That of a new comment goes into the queue of the
comment reader too, each for itself: when one queue is full (receiver.py has the sizes), the other still gets it. The
webhook is answered with 503 then, which the plugin's delivery log shows, and the log here says what was lost.
"""
import json
import queue
import socket
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler

from shared.connections import CONNECTION_TIMEOUT_SECONDS, REPLY_SENDING_SECONDS
from services.paca_receiver.board_webhook import check_webhook
from services.paca_receiver.receiver_log import write_log
from services.paca_receiver.start_draft import StartWay, check_start_request, start


class IncomingRequestHandler(BaseHTTPRequestHandler):
    def handle(self):
        self.reply_by = time.monotonic() + CONNECTION_TIMEOUT_SECONDS - REPLY_SENDING_SECONDS
        hang_up_timer = threading.Timer(CONNECTION_TIMEOUT_SECONDS, self.hang_up)
        hang_up_timer.daemon = True
        hang_up_timer.start()
        try:
            self.connection.do_handshake()   # here and not in accept(), where one client would hold all others
            super().handle()
        except OSError as exc:   # also what ssl raises
            write_log(self.server.store, f'a connection failed: {exc}')
        finally:
            hang_up_timer.cancel()

    def hang_up(self):
        write_log(self.server.store, f'a connection was cut after {CONNECTION_TIMEOUT_SECONDS} seconds')
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:   # the client was faster
            pass

    def do_POST(self):
        """Check the request, queue the board event or start the draft, reply."""
        if self.is_board_webhook():
            return self.receive_board_webhook()
        if self.is_start_draft_request():
            return self.start_draft()
        return self.reply(404, 'another path')

    def is_board_webhook(self):
        return self.path == self.server.webhook_path

    def is_start_draft_request(self):
        """Without the secret for it there is no such path."""
        return self.server.start_secret and self.path == self.server.start_path

    def receive_board_webhook(self):
        cfg = self.server.settings_reader.last_good
        status, reason, board_event = check_webhook(cfg, self.server.webhook_secret, self.headers, self.rfile.read)
        if board_event and (full_queues := self.queue_board_event(board_event)):
            status, reason = 503, f"{' and '.join(full_queues)}, this one is lost: {json.dumps(board_event)}"
        self.reply(status, reason)

    def queue_board_event(self, board_event):
        """Returns the words for the log about each queue that was full."""
        queues, full_queues = {'board events': self.server.board_events}, []
        if board_event['event'] == 'task.comment.added':
            queues['new comments'] = self.server.new_comments
        for what_waits, waiting in queues.items():
            try:
                waiting.put_nowait(board_event)
            except queue.Full:
                full_queues.append(f'{waiting.maxsize} {what_waits} wait already')
        return full_queues

    def start_draft(self):
        cfg, store = self.server.settings_reader.last_good, self.server.store
        status, reason, key = check_start_request(cfg, store, self.server.start_secret, self.headers, self.rfile.read)
        answer_json = ''
        if key:
            answer_json = json.dumps(start(cfg, key, StartWay.CHAT, self.reply_by - time.monotonic(),
                                           lambda line: write_log(store, line)))
            reason = f'{key} by chat: {answer_json}'
        self.reply(status, reason, answer_json.encode())

    def reply(self, status, reason, body=b''):
        self.send_response(status)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        write_log(self.server.store, f'{status} {reason}')

    def send_error(self, code, message=None, explain=None):
        """http.server's own refusals: another method, or no HTTP. Its page and its log would repeat the request."""
        self.reply(code, 'not a POST request')

    def log_message(self, *args):
        pass


def tls_context(receiver):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        context.load_cert_chain(receiver['cert_file'], receiver['key_file'])
    except OSError as exc:
        raise OSError(f'paca_receiver.cert_file and key_file: {exc}') from None
    return context
