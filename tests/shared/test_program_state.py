"""shared/program_state.py: what is told of a program, by a clock of the test's own. A lock is held by a file that the
test opened itself."""
import fcntl
import os
import tempfile
import tomllib
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from shared.connections import GATE_SECONDS, SESSION_TIMEOUT_SECONDS
from shared.kit_folder import KIT_FOLDER as ROOT
from shared.program_state import (PACA_RECEIVER, PR_WATCH, ProgramState, begin_to_run, find_program_state, is_locked,
                                  program_lines, seconds_until_too_old, write_heartbeat)
from shared.store import Store
from tests.helpers.receiver import settings

NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)


class ProgramStateTest(unittest.TestCase):
    def setUp(self):
        self.dir = self.enterContext(tempfile.TemporaryDirectory())
        self.cfg = {**settings(self.dir), 'watch': tomllib.loads((ROOT / 'workplace.toml').read_text())['watch']}
        self.cfg['paca']['enabled'] = True
        self.now = NOW
        self.enterContext(mock.patch('shared.program_state.utcnow', lambda: self.now))

    def folder(self, program, heartbeat=None, lock=False, held=None, stopped_at=None):
        """The folder of this program with these files; `held` is how the lock is held."""
        folder = Path(self.cfg['state_dir'], program.name)
        for file in folder.glob('*'):
            file.unlink()
        folder.mkdir(parents=True, exist_ok=True)
        if heartbeat is not None:
            (folder / 'heartbeat').write_bytes(heartbeat)
        if lock or held:
            file = self.enterContext(open(folder / program.lock_file, 'w'))
            if held:
                fcntl.flock(file, held)
        if stopped_at:
            (folder / 'stopped_by_person').touch()
            os.utime(folder / 'stopped_by_person', (stopped_at.timestamp(),) * 2)
        return folder

    def test_each_state_and_its_line(self):
        held, at, stop = fcntl.LOCK_EX, NOW - timedelta(seconds=1200), NOW - timedelta(hours=3)
        fresh, old, last = b'2026-12-13T11:40:00Z\n', b'2026-12-13T11:39:59Z', 'last heartbeat is from '
        starts_it = 'services/paca_receiver/start.sh starts it'
        for files, program_state, time, words in (
                ({'heartbeat': fresh, 'held': held}, ProgramState.RUNS, at,
                 'runs: its last heartbeat is 1200 seconds old'),
                ({'heartbeat': fresh, 'held': held, 'stopped_at': stop}, ProgramState.RUNS, at, 'runs: '),
                ({'heartbeat': old, 'held': held}, ProgramState.HANGS, at - timedelta(seconds=1),
                 f'hangs: it holds its lock, but its {last}2026-12-13T11:39:59Z'),
                ({'heartbeat': fresh, 'lock': True, 'stopped_at': stop}, ProgramState.STOPPED_BY_PERSON, stop,
                 f'does not run: a person stopped it at 2026-12-13T09:00:00Z. {starts_it}'),
                ({'heartbeat': fresh, 'lock': True}, ProgramState.DEAD, at,
                 f'is dead: start.sh did not stop it, and its {last}2026-12-13T11:40:00Z. {starts_it}'),
                ({'heartbeat': fresh}, ProgramState.DEAD, at, 'is dead: '),
                ({'lock': True}, ProgramState.DEAD, None,
                 f'is dead: start.sh did not stop it, and its {last}an unknown time. {starts_it}'),
                ({}, ProgramState.NEVER_STARTED, None, f'was never started. {starts_it}')):
            with self.subTest(files):
                self.folder(PACA_RECEIVER, **files)
                self.assertEqual(find_program_state(self.cfg, PACA_RECEIVER), (program_state, time))
                _, (said, line) = program_lines(self.cfg)
                self.assertEqual(said, program_state)
                self.assertTrue(line.startswith(f'PROGRAM devloop-paca-receiver {words}'), line)

    def test_a_heartbeat_without_a_time_that_has_been_counts_as_too_old(self):
        for heartbeat in (None, b'', b'\xff\xfe', b'soon', b'2026-12-13T11:59:00', b'2026-12-13T12:00:01Z'):
            with self.subTest(heartbeat):
                self.folder(PR_WATCH, heartbeat, held=fcntl.LOCK_EX)
                self.assertEqual(find_program_state(self.cfg, PR_WATCH)[0], ProgramState.HANGS)
                self.folder(PR_WATCH, heartbeat, lock=True)
                self.assertEqual(find_program_state(self.cfg, PR_WATCH)[0], ProgramState.DEAD)

    def test_how_old_is_too_old_follows_from_the_interval(self):
        for program, table, name, step in ((PR_WATCH, 'watch', 'interval_seconds', GATE_SECONDS),
                                           (PACA_RECEIVER, 'paca_receiver', 'read_interval_seconds',
                                            SESSION_TIMEOUT_SECONDS)):
            for interval, limit in ((7, 7 + step), (step + 9, 2 * step + 18), ('7', float('inf'))):
                self.cfg[table][name] = interval        # '7' is wrong: the program goes on with one from before
                self.assertEqual(seconds_until_too_old(self.cfg, program), limit, (program.name, interval))

    def test_a_program_that_has_its_lock_removes_the_note_and_writes_a_heartbeat_and_a_second_one_ends(self):
        folder = self.folder(PR_WATCH, b'old', stopped_at=NOW)
        store = Store(self.cfg, PR_WATCH.name)
        with begin_to_run(store, PR_WATCH):
            self.assertEqual(find_program_state(self.cfg, PR_WATCH), (ProgramState.RUNS, NOW))
            self.assertFalse((folder / 'stopped_by_person').exists())
            (folder / 'stopped_by_person').touch()
            self.now += timedelta(seconds=5)
            with self.assertRaisesRegex(SystemExit, r'^another devloop-pr-watch is already running \(state/devloop-pr-w'
                                                    r'atch/watch\.lock\)$'):
                begin_to_run(store, PR_WATCH)
            self.assertTrue((folder / 'stopped_by_person').exists())
            self.assertEqual(((folder / 'heartbeat').read_text(), (folder / 'watch.lock').read_text()),
                             ('2026-12-13T12:00:00Z\n', f'{os.getpid()}\n'))
        self.assertEqual(find_program_state(self.cfg, PR_WATCH)[0], ProgramState.STOPPED_BY_PERSON)

    def test_a_look_at_the_lock_does_not_make_a_start_fail(self):
        look = open(self.folder(PR_WATCH, lock=True) / 'watch.lock')
        self.addCleanup(look.close)
        fcntl.flock(look, fcntl.LOCK_SH)

        def is_locked_as_the_look_ends(path):
            look.close()
            return is_locked(path)
        with mock.patch('shared.program_state.is_locked', side_effect=is_locked_as_the_look_ends) as asked, \
                begin_to_run(Store(self.cfg, PR_WATCH.name), PR_WATCH):
            asked.assert_called_once()
        self.assertEqual(find_program_state(self.cfg, PR_WATCH), (ProgramState.DEAD, NOW))

    def test_a_heartbeat_that_cannot_be_written_is_a_line_in_the_log_and_ends_nothing(self):
        store = Store(self.cfg, PR_WATCH.name)
        os.mkdir(store.path('heartbeat'))
        with begin_to_run(store, PR_WATCH):
            self.assertIn('the heartbeat was not written: Is a directory', Path(store.path('log.md')).read_text())
            self.assertEqual(find_program_state(self.cfg, PR_WATCH), (ProgramState.HANGS, None))
        with mock.patch.object(Store, 'log', side_effect=OSError(28, 'No space left on device')) as log:
            write_heartbeat(store)
            log.assert_called_once()

    def test_without_a_board_or_the_settings_of_the_receiver_nothing_is_said_of_it_and_a_look_writes_nothing(self):
        def names():
            return [line.split()[1] for _, line in program_lines(self.cfg)]
        self.assertEqual(names(), ['devloop-pr-watch', 'devloop-paca-receiver'])
        self.cfg['paca_receiver']['cert_file'] = ''
        self.assertEqual(names(), ['devloop-pr-watch'])
        self.cfg['paca_receiver']['cert_file'], self.cfg['paca']['enabled'] = '/x', False
        self.assertEqual(names(), ['devloop-pr-watch'])
        self.assertEqual(os.listdir(self.dir), [])


if __name__ == '__main__':
    unittest.main()
