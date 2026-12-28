"""The time now, in UTC, and its text. Library only."""
from datetime import datetime, timezone


def utcnow():
    return datetime.now(timezone.utc)


def time_text(time):
    """Such as 2026-12-28T09:30:00Z, the form in the records and the messages of the kit."""
    return time.strftime('%Y-%m-%dT%H:%M:%SZ')
