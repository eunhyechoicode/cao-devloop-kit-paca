"""What the checks of a webhook (board_webhook.py) and of a request to start a draft (start_draft.py) share.

The secret is the file's bytes without the space around them: the plugin takes any text, and its form cuts that
space too.
"""
import hashlib
import hmac
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
from shared.clock import utcnow  # noqa: E402
from shared.paca.api import PacaError  # noqa: E402
from shared.private_file import read_private  # noqa: E402


def check_signed_body(receiver, secret, signature_header, headers, read):
    """(0, '', the raw body), or (status, reason, None) when it is refused. `read(n)` gives n bytes of the body; it is
    not called before the size is known to be allowed."""
    length = headers.get('Content-Length', '')
    if not re.fullmatch(r'[0-9]{1,12}', length):
        return 411, 'no usable Content-Length', None
    if int(length) > receiver['max_body_bytes']:
        return 413, 'the body is over max_body_bytes', None
    raw = read(int(length))
    signature = 'sha256=' + hmac.new(secret, raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature.encode(), headers.get(signature_header, '').encode()):
        return 401, 'a missing or wrong signature', None
    return 0, '', raw


def id_or_none(value):
    """`value` if it has the form of an id, an alias or an event's name, else None."""
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', value) else None


def is_recent(sent_at, seconds, ahead=float('inf')):
    """Is this time at most `seconds` old, and at most `ahead` seconds in the future?"""
    try:   # without the decimals: there may be nine of them, and this format reads none
        sent = datetime.strptime(re.sub(r'\.[0-9]+Z$', 'Z', sent_at), '%Y-%m-%dT%H:%M:%S%z')
    except (TypeError, ValueError):
        return False
    return -ahead <= (utcnow() - sent).total_seconds() <= seconds


def read_secret(receiver, name='secret_file'):
    secret = read_private(receiver[name])
    if not secret:
        raise PacaError(0, f'{receiver[name]} is empty')
    return secret
