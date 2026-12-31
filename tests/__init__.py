"""Python loads this before any test file, whether all of them run or one alone: so the guard is there in every test."""
from tests.helpers.signal_guard import guard_kill_and_killpg

guard_kill_and_killpg()
