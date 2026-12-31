"""The numbers of a Story that the board can show, in the kit's words. `paca.custom_fields` in the settings gives each
one the key of its custom field in Paca."""
from enum import StrEnum


class StoryNumber(StrEnum):
    """A number of the table that `devloop story stats` prints."""
    TOTAL_MINUTES = 'total_minutes'
    ESTIMATED_COST = 'estimated_cost'                   # of all roles
    FIX_ROUNDS = 'fix_rounds'
    FAILED_FINAL_REVIEWS = 'failed_final_reviews'       # how often the final review asked for changes
    FAILED_VERIFIES = 'failed_verifies'                 # failed builds and tests of the pull request
    DEVELOPER_TOOL_CALLS = 'developer_tool_calls'       # of both developers
