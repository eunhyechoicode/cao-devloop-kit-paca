"""The time now, in UTC. Library only."""
from datetime import datetime, timezone


def utcnow():
    return datetime.now(timezone.utc)
