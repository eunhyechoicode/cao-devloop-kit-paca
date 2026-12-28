"""What a check says about a commit, read the same way by the merge gate and by devloop-pr-watch. Library only."""
from enum import StrEnum

GREEN = {'success', 'neutral', 'skipped'}       # GitHub's words: with these conclusions a completed run is no failure


class CheckResult(StrEnum):
    """The kit's words for a check run and for a commit status. GitHub has more, such as `cancelled` or `error`."""
    SUCCESS = 'success'
    FAILURE = 'failure'             # also a conclusion or a commit status that the kit does not know
    PENDING = 'pending'             # not completed yet
