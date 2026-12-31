"""The time now, in UTC, and its text. Library only."""
from datetime import datetime, timezone


def utcnow():
    return datetime.now(timezone.utc)


def time_text(time):
    """Such as 2026-12-28T09:30:00Z, the form in the records and the messages of the kit."""
    return time.strftime('%Y-%m-%dT%H:%M:%SZ')


def time_text_with_milliseconds(time):
    """Such as 2026-12-28T09:30:00.123Z, the form in the conversation files of Claude Code and Codex."""
    return time.isoformat(timespec='milliseconds').replace('+00:00', 'Z')
