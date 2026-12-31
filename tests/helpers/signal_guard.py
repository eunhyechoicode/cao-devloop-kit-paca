"""Stands before os.kill and os.killpg in the test run, so that no test can end processes that it did not start."""
import os


class SignalRefused(BaseException):
    """No Exception: the code under test catches those, and the test would pass."""


def refuse_wrong_numbers(send_signal):
    """`send_signal`, which is os.kill or os.killpg, for real whole numbers above 1 only."""
    def send_to_right_number(number, signal_number):
        # The type comes first: a MagicMock counts as 1 wherever a whole number is asked for.
        if type(number) is not int or number <= 1:
            raise SignalRefused(f'a signal to {number!r}: only a real whole number above 1 names one process or group '
                                'that the test can have started')
        return send_signal(number, signal_number)
    return send_to_right_number


def guard_kill_and_killpg():
    os.kill = refuse_wrong_numbers(os.kill)
    os.killpg = refuse_wrong_numbers(os.killpg)
