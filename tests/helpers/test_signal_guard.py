"""The guard before os.kill and os.killpg. No test here can send a signal: each first puts recorders in the place of
both calls of the system, and the guard before those."""
import json
import os
import signal
import subprocess
import sys
import unittest
from contextlib import suppress
from unittest import mock

from shared.kit_folder import KIT_FOLDER as ROOT
from tests.helpers.signal_guard import SignalRefused, guard_kill_and_killpg

# A test run with recorders in the place of both calls of the system from its start on. Its arguments are those of
# `python3 -m unittest`. It prints what reached the recorders, and which calls refused the number 1.
TEST_RUN_WITH_RECORDERS = '''
import json, os, sys, unittest
reached, refused = [], []
os.kill = lambda *sent: reached.append(['kill', *sent])
os.killpg = lambda *sent: reached.append(['killpg', *sent])
unittest.main(module=None, argv=sys.argv, exit=False)
os.kill(2, 15)
os.killpg(2, 1)
for name in 'kill', 'killpg':
    try:
        getattr(os, name)(1, 9)
    except BaseException as error:
        refused.append([name, type(error).__name__])
print(json.dumps([reached, refused]))
'''
NO_TEST = ['-k', 'no test has this name']


class SignalGuardTest(unittest.TestCase):
    def setUp(self):
        self.reached = []
        recorders = mock.patch.multiple(os, kill=lambda *sent: self.reached.append(('kill', *sent)),
                                        killpg=lambda *sent: self.reached.append(('killpg', *sent)))
        recorders.start()
        self.addCleanup(recorders.stop)
        guard_kill_and_killpg()

    def test_a_wrong_number_is_refused_and_reaches_nothing(self):
        counts_as_2 = mock.MagicMock(**{'__index__.return_value': 2, '__int__.return_value': 2})
        for send_signal in (os.kill, os.killpg):
            for number in (1, 0, -1, mock.MagicMock(), mock.MagicMock(spec=int), counts_as_2):
                with self.subTest(send_signal=send_signal, number=number):
                    with self.assertRaisesRegex(SignalRefused, 'only a real whole number above 1'):
                        send_signal(number, signal.SIGKILL)
        self.assertEqual(self.reached, [])

    def test_a_refusal_fails_the_test_also_when_the_code_under_test_catches_exception(self):
        cannot_be_written_out = mock.MagicMock(__repr__=mock.Mock(side_effect=ValueError))
        for send_signal in (os.kill, os.killpg):
            def code_under_test():
                with suppress(Exception):
                    send_signal(cannot_be_written_out, signal.SIGKILL)
            with self.subTest(send_signal=send_signal):
                result = unittest.FunctionTestCase(code_under_test).run()
                self.assertEqual((len(result.errors), result.wasSuccessful()), (1, False))
        self.assertEqual(self.reached, [])

    def test_every_test_run_has_the_guard_and_each_call_passes_a_right_number_on_to_its_own(self):
        for run in (['discover', '-s', 'tests', '-t', '.', '-p', 'test_clock.py'], ['tests.shared.test_clock']):
            with self.subTest(run):
                done = subprocess.run([sys.executable, '-c', TEST_RUN_WITH_RECORDERS, *run, *NO_TEST], cwd=ROOT,
                                      capture_output=True, text=True)
                self.assertIn('Ran 0 tests', done.stderr)
                self.assertEqual(json.loads(done.stdout), [
                    [['kill', 2, 15], ['killpg', 2, 1]], [['kill', 'SignalRefused'], ['killpg', 'SignalRefused']]])


if __name__ == '__main__':
    unittest.main()
