"""The links to Paca's pages: the one that opens a task, and what takes them out of a text for GitHub. Library only."""
import re

from shared.settings import ADDRESS, board_on, dotted


def task_link(cfg, key):
    """The address that opens a Story, a draft or a task in Paca's web interface, by its key alone. '' with the board
    off, and without a usable address: a mistyped one is for check_paca() to report, and must not be sent out.
    Read in the source of Paca v0.24.0, not tried: /<KEY> leads to the task's page."""
    address = dotted(cfg, 'paca.web_url') or dotted(cfg, 'paca.url')
    if not board_on(cfg) or not re.fullmatch(ADDRESS, str(address)):
        return ''
    return f"{address.rstrip('/')}/{key}"


def board_links(cfg):
    """May Paca's address be on GitHub, in the task records and in alerts?"""
    return dotted(cfg, 'doc_tasks.board_links') is True


def for_github(cfg, text):
    """The text with Paca's own addresses replaced by "(board)", unless board_links(): a text from the board, such as
    a task's title, may hold one. This helps against a slip: another spelling of the address stays."""
    found = [str(dotted(cfg, f'paca.{name}') or '').rstrip('/') for name in ('web_url', 'url')]
    found = sorted(filter(None, found), key=len, reverse=True)   # one may begin with the other
    if board_links(cfg) or not found:
        return text
    # Another address may only begin like ours: it stays when a letter or a digit follows, directly or after one dot or
    # some hyphens, and then any underscores. An underscore alone may close an emphasis.
    return re.sub(f"(?:{'|'.join(map(re.escape, found))})" + r'(?!(?:\.|-+)?_*[^\W_])', '(board)', text, flags=re.I | re.A)
