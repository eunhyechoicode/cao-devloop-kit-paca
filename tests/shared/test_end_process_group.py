"""For each wrong number both calls of the system are replaced first, so that a mistake ends nothing. One test sends a
real signal, to a group that it started."""
import ast
import os
import select
import signal
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from shared.end_process_group import WrongProcessGroup, end_process_group
from tests.helpers.python_files import TREES


def names_kill_or_killpg(node):
    """Whether this is os.kill or os.killpg, called or handed on, or takes one of them from os."""
    if isinstance(node, ast.ImportFrom):
        return node.module == 'os' and any(alias.name in ('kill', 'killpg') for alias in node.names)
    return isinstance(node, ast.Attribute) and ast.unparse(node) in ('os.kill', 'os.killpg')


class EndProcessGroupTest(unittest.TestCase):
    def assert_refused(self, process_group, reason):
        sent = []
        with mock.patch.multiple(os, kill=lambda *args: sent.append(args), killpg=lambda *args: sent.append(args)):
            with self.assertRaisesRegex(WrongProcessGroup, reason):
                end_process_group(process_group)
        self.assertEqual(sent, [])

    def test_a_number_of_1_or_less_is_refused(self):
        for number in (1, 0, -1):
            with self.subTest(number):
                self.assert_refused(number, 'is 1 or less')

    def test_a_stand_in_for_a_number_is_refused(self):
        stand_ins = {
            'counts as 1': mock.MagicMock(),
            'counts as 2': mock.MagicMock(**{'__index__.return_value': 2, '__int__.return_value': 2}),
            'is an int for isinstance()': mock.MagicMock(spec=int),
            'cannot be written out': mock.MagicMock(__repr__=mock.Mock(side_effect=ValueError))}
        for what_it_does, stand_in in stand_ins.items():
            with self.subTest(what_it_does):
                self.assert_refused(stand_in, 'is no real whole number')

    def test_the_own_process_group_is_refused(self):
        own_group = os.getpid() + 1     # not the process id: a program that leads its group has one number for both
        with mock.patch.object(os, 'getpgrp', return_value=own_group):
            self.assert_refused(own_group, "is the kit's own")

    def test_every_program_of_a_group_is_ended(self):
        with subprocess.Popen('sleep 10 & echo started; wait', shell=True, stdout=subprocess.PIPE,
                              process_group=0) as shell:
            self.assertEqual(shell.stdout.readline(), b'started\n')
            end_process_group(shell.pid)
            self.assertTrue(select.select([shell.stdout], [], [], 5)[0], 'a program of the group still runs')
            self.assertEqual((shell.stdout.read(), shell.wait()), (b'', -signal.SIGKILL))

    def test_no_other_code_of_the_kit_calls_os_kill_or_os_killpg(self):
        """Each place is the file, the function or class there, and the call."""
        places = [(path, getattr(statement, 'name', ''), ast.unparse(node)) for path in TREES
                  if path.parts[0] != 'tests' for statement in TREES[path].body for node in ast.walk(statement)
                  if names_kill_or_killpg(node)]
        self.assertEqual(places, [(Path('shared/end_process_group.py'), 'end_process_group', 'os.killpg')])


if __name__ == '__main__':
    unittest.main()
