"""shared/connections.py: its list names each file of the kit that opens a connection or waits by the clock, and no file
has a number of its own for how long.

Looked at is the text of each Python file outside tests/. A file opens or serves a connection when it names one of the
NETWORK_MODULES. It waits by the clock when it calls sleep(), Timer(), or wait() or join() with a time, when it gives a
`timeout`, also as the third argument of urlopen(), when it adds to time.time() or time.monotonic(), and when it divides
a time by another (`//`). A function of the kit with a parameter that is named like a time (TIME_NAME) counts as such a
call too. A number is found in the time itself, and behind a name to which the same file gives it.

It cannot see:
- shell scripts and systemd units: the `sleep 2` in services/start_in_tmux.sh, and RestartSec;
- what a started program connects to (gh, cao, git, openssl, npx with Paca's MCP server, the command for alerts), and
  that one is started without a time limit;
- a connection through another module, and a call through another name, such as `pause = time.sleep`;
- a wait without a time, such as the one for a lock, and an age that is compared, such as that of an agent's output;
- a time in join() with a name that is not like TIME_NAME, and one in the get() of a queue without the word `timeout`;
- a number that comes through two names, out of a loop or from another file, and a 0, which is no wait;
- whether the words of an entry are true, and whether the entry that names a file is about what that file does."""
import ast
import re
import tomllib
import unittest
from dataclasses import astuple
from pathlib import Path

from shared.connections import (CONNECTIONS, GATE_SECONDS, GH_TIMEOUT_SECONDS, LOCK_SECONDS,
                                START_TOOL_ANSWER_TIMEOUT_SECONDS, TURN_OFF_SECONDS, TURN_OFF_WITHOUT_RECORDS_SECONDS,
                                ConnectionWay)
from shared.kit_folder import KIT_FOLDER as ROOT
from tests.helpers.python_files import TREES

CODE = {path: tree for path, tree in TREES.items() if path.parts[0] != 'tests'}
NETWORK_MODULES = {'urllib.request', 'http.client', 'http.server', 'socket', 'ssl'}
CLOCKS = {'time.time()', 'time.monotonic()'}
TIME_NAME = re.compile(r'(^|_)(timeout|seconds)$', re.IGNORECASE)


def last_name(node):
    """`c` of a.b.c, and `a` of a."""
    return getattr(node, 'attr', getattr(node, 'id', ''))


def functions_with_a_time(tree):
    """(name, position of the time) of each function of this file that takes one, and of each class."""
    for holder in [node for node in ast.walk(tree) if isinstance(node, (ast.Module, ast.ClassDef))]:
        for function in [node for node in holder.body if isinstance(node, ast.FunctionDef)]:
            names = [arg.arg for arg in function.args.args if arg.arg != 'self']
            yield from ((holder.name if function.name == '__init__' else function.name, position)
                        for position, name in enumerate(names) if TIME_NAME.search(name))


# The name of a call -> the position of its time.
WAITS = {**dict(found for tree in CODE.values() for found in functions_with_a_time(tree)),
         'sleep': 0, 'Timer': 0, 'wait': 0, 'join': 0, 'urlopen': 2}


def is_time(call, value):
    """The join() of a text takes no time."""
    return last_name(call.func) != 'join' or isinstance(getattr(value, 'value', None), (int, float)) \
        or bool(TIME_NAME.search(last_name(value)))


def operands(node):
    return operands(node.left) + operands(node.right) if isinstance(node, ast.BinOp) else [node]


def times(tree):
    """Each time by which this file waits."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            yield from (keyword.value for keyword in node.keywords if TIME_NAME.search(keyword.arg or '')
                        or (last_name(node.func), keyword.arg) == ('Timer', 'interval'))
            position = WAITS.get(last_name(node.func), len(node.args))
            yield from (value for value in node.args[position:position + 1] if is_time(node, value))
        if isinstance(node, ast.BinOp) and CLOCKS & {ast.unparse(part) for part in operands(node)}:
            yield from (part for part in operands(node) if not isinstance(part, ast.Call))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.FloorDiv) \
                and TIME_NAME.search(last_name(node.right)):
            yield node.left     # how many waits fit in this time


def connects_or_waits(tree):
    named = {ast.unparse(node) for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            named.update(alias.name for alias in node.names)
        if isinstance(node, ast.ImportFrom):
            named.update([node.module, *(f'{node.module}.{alias.name}' for alias in node.names)])
    return bool(NETWORK_MODULES & named or list(times(tree)))


def numbers(tree):
    """The numbers that this file itself has for its times."""
    given = [(ast.unparse(node.targets[0]), node.value) for node in ast.walk(tree) if isinstance(node, ast.Assign)]
    given += [(arg.arg, value) for node in ast.walk(tree) if isinstance(node, ast.arguments)
              for arg, value in zip(node.args[::-1], node.defaults[::-1])]
    waits = list(times(tree))
    names = {ast.unparse(node) for value in waits for node in ast.walk(value)
             if isinstance(node, (ast.Name, ast.Attribute))}
    return sorted({node.value for value in waits + [value for name, value in given if name in names]
                   for node in ast.walk(value) if isinstance(node, ast.Constant)
                   and type(node.value) in (int, float) and node.value})


class ConnectionsTest(unittest.TestCase):
    def test_each_entry_says_everything(self):
        for connection in CONNECTIONS:
            with self.subTest(f'{connection.opened_by} to {connection.to}'):
                self.assertIsInstance(connection.way, ConnectionWay)
                self.assertEqual([part for part in astuple(connection) if part == ''], [])
                self.assertTrue(connection.files)
                self.assertEqual([file for file in connection.files if not (ROOT / file).is_file()], [])

    def test_the_entries_name_each_setting_with_a_time_and_no_other(self):
        settings = tomllib.loads((ROOT / 'workplace.toml').read_text(encoding='utf-8'))
        self.assertEqual({name for connection in CONNECTIONS for name in connection.settings},
                         {f'{table}.{name}' for table in ('paca_receiver', 'watch') for name in settings[table]
                          if name.endswith('_seconds')})

    def test_each_number_of_the_module_is_in_an_entry(self):
        given = {ast.unparse(node.targets[0]): node.value for node in CODE[Path('shared/connections.py')].body
                 if isinstance(node, ast.Assign)}
        used = {node.id for node in ast.walk(given.pop('CONNECTIONS')) if isinstance(node, ast.Name)}
        self.assertEqual(set(given) - used, set())

    def test_each_file_that_connects_or_waits_is_in_an_entry(self):
        listed = {Path(file) for connection in CONNECTIONS for file in connection.files}
        self.assertEqual([str(path) for path, tree in CODE.items() if connects_or_waits(tree) and path not in listed],
                         [])

    def test_no_file_has_a_number_of_its_own_for_a_time(self):
        """But for start_tool.py, which is copied to another machine alone: its number is the one of the list."""
        self.assertEqual({str(path): numbers(tree) for path, tree in CODE.items() if numbers(tree)},
                         {'agents/analyst/start_tool.py': [START_TOOL_ANSWER_TIMEOUT_SECONDS]})

    def test_the_merge_gate_ends_before_devloop_pr_watch_cuts_it_off(self):
        self.assertLess(LOCK_SECONDS + LOCK_SECONDS + GH_TIMEOUT_SECONDS, GATE_SECONDS)    # it waits for two locks
        self.assertLess(LOCK_SECONDS + TURN_OFF_WITHOUT_RECORDS_SECONDS, GATE_SECONDS)
        self.assertLess(LOCK_SECONDS + TURN_OFF_SECONDS, TURN_OFF_WITHOUT_RECORDS_SECONDS)     # the look is between

    def test_what_connects_or_waits_and_what_does_not(self):
        for source in ('import urllib.request', 'from http.server import HTTPServer', 'from http import client',
                       'import socket as s', 'urllib.request.urlopen(url)', 'time.sleep(pause)', 'sleep(pause)',
                       'threading.Timer(pause, stop)', 'done.wait(pause)', 'thread.join(5)',
                       'thread.join(QUIET_SECONDS)', 'subprocess.run(gh, timeout=limit)', 'events.get(timeout=limit)',
                       'end = time.time() + limit', 'left = end - time.monotonic()', 'records_locked(cfg, limit)',
                       'Cao(cfg, limit)', 'threading.Timer(interval=pause, function=stop)',
                       'urlopen(request, None, limit)', 'range(limit // QUIET_SECONDS)'):
            self.assertTrue(connects_or_waits(ast.parse(source)), source)
        for source in ('import urllib.parse', 'from http import HTTPStatus', "', '.join(names)", 'thread.join()',
                       'server.wait()', "row.get('note', 5)", 'now = time.time()', 'subprocess.run(gh)',
                       'records_locked(cfg)', 'super().__init__(status, detail)', 'count //= 2'):
            self.assertFalse(connects_or_waits(ast.parse(source)), source)

    def test_which_numbers_are_found(self):
        for source in ('time.sleep(7)', 'threading.Timer(7, stop)', 'thread.join(7)', 'run(gh, timeout=7)',
                       'LIMIT = 7\nrun(gh, timeout=LIMIT)', 'def ask(limit=7): run(gh, timeout=limit)',
                       'self.limit = 7\nrun(gh, timeout=limit or self.limit)', 'end = time.monotonic() + LIMIT - 7',
                       "time.sleep(cfg['watch']['interval_seconds'] * 7)", 'records_locked(cfg, 7)',
                       'records_locked(cfg, wait_seconds=7)', 'cao.post(path, timeout=7)',
                       'threading.Timer(interval=7, function=stop)', 'urlopen(request, None, 7)',
                       'range(7 // QUIET_SECONDS)'):
            self.assertEqual(numbers(ast.parse(source)), [7], source)
        for source in ('time.sleep(QUIET_SECONDS)', 'time.sleep(0)', 'PAGE_SIZE = 7\ntime.sleep(QUIET_SECONDS)',
                       "run(gh, 7, timeout=cfg['watch']['interval_seconds'])", 'now = int(time.time()) - 7'):
            self.assertEqual(numbers(ast.parse(source)), [], source)


if __name__ == '__main__':
    unittest.main()
