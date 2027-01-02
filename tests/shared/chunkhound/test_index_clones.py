"""ChunkHound's index in the clones, with a stand-in for ChunkHound and real clones of git."""
import contextlib
import fcntl
import io
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from shared.chunkhound.index_clones import HAS_GAPS, index_clones
from shared.chunkhound.index_state import (IndexInUse, index_locked, is_marked_with_provider, path_of_gaps_mark,
                                           state_path)
from shared.chunkhound.run_chunkhound import NO_ANSWER, count_files_skipped_for_time_limit, reports_no_errors
from shared.kit_folder import KIT_FOLDER
from tests.helpers.chunkhound import COMPLETE, KEY, ChunkHoundCase

LINES = '.chunkhound/\n.chunkhound.json\n'
LONG = 60       # seconds that a slow ChunkHound takes: no test may last so long
WITH_ERRORS = COMPLETE.replace('Errors: 0', 'Errors: 2')
WITH_TIMEOUT = (COMPLETE.replace('Errors:', '  Timeout: 12 files\nErrors:')
                + f'Skipped Due to Timeout (12):\n  {KEY}.py\n')
SKIPPED = ('files that ChunkHound skipped for its own time limit: 12. Before a forced run, set a higher '
           'CHUNKHOUND_INDEXING__PER_FILE_TIMEOUT_SECONDS in the environment, or name the file under '
           "indexing.exclude in ChunkHound's settings")
NO_ZERO = 'ChunkHound did not report `Errors: 0 files`'
# A command of the kit in a process of its own, which the test can end: with Ctrl-C also where the test run ignores it.
INDEX = '''import json, signal, sys
from shared.chunkhound import run_chunkhound
from shared.chunkhound.index_clones import index_clones
signal.signal(signal.SIGINT, signal.default_int_handler)
run_chunkhound.CHUNKHOUND_INDEX_TIMEOUT_SECONDS = int(sys.argv[2])
index_clones(json.loads(sys.argv[1]))'''
# ChunkHound starts another process, which inherits its pipes, and goes on when that one runs. Each has a lock on a file
# while it runs.
STARTS_ANOTHER = f'''import subprocess
file = open({{first!r}}, 'w')
fcntl.flock(file, fcntl.LOCK_EX)
subprocess.Popen([sys.executable, '-I', '-c', """import fcntl, time
file = open({{other!r}}, 'w')
fcntl.flock(file, fcntl.LOCK_EX)
print('runs', file=file, flush=True)
time.sleep({LONG})"""])
end = time.monotonic() + {LONG / 4}
while not os.path.exists({{other!r}}) or not os.path.getsize({{other!r}}):
    if time.monotonic() > end: sys.exit('the other process did not say that it runs')
    time.sleep(0.01)
print('runs', file=file, flush=True)
'''
# The process that keeps the time limit. It ends with an error when it ends a group whose first process it has waited
# for already, and reads so slowly that ChunkHound ends long before all is read.
CHECKS_THE_ORDER = '''import os
from shared.chunkhound import run_with_time_limit
from shared.end_process_group import end_process_group
def end_checked(group):
    os.waitid(os.P_PID, group, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    end_process_group(group)
run_with_time_limit.end_process_group = end_checked
run_with_time_limit.MOST_BYTES_AT_ONCE = 1
run_with_time_limit.main()'''
# The same process on a system that refuses to watch a pipe.
CANNOT_WATCH = '''from selectors import DefaultSelector
from shared.chunkhound import run_with_time_limit
def refuse(*_):
    raise OSError('refused')
DefaultSelector.register = refuse
run_with_time_limit.main()'''


class IndexClonesTest(ChunkHoundCase):
    def index(self, **how):
        """The lines that are printed. None has the key, and neither has a file that the kit keeps."""
        out = io.TextIOWrapper(io.BytesIO(), encoding='utf-8')      # it refuses what is no UTF-8, as the real one
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            index_clones(self.cfg, **how)
        out.seek(0)
        printed = out.read()
        self.assertNotIn(KEY, printed)
        for file in Path(self.cfg['state_dir']).rglob('*.*'):
            self.assertNotIn(KEY, file.read_text() if file.is_file() else '')
        return printed.splitlines()

    def one_clone(self):
        clone = self.make_clone('one')
        self.has_chunkhound(DEVELOPER=clone)
        return clone

    def assert_clean(self, clone):
        self.assertTrue((clone / '.chunkhound' / 'db' / 'chunks.db').exists())
        self.assertEqual(self.git(clone, 'status', '--porcelain'), '')

    def test_each_clone_gets_its_index_and_a_later_run_brings_it_up_to_date(self):
        clones = [self.make_clone(name) for name in ('conductor', 'developer')]
        self.has_chunkhound(CONDUCTOR=clones[0], DEVELOPER=clones[1])
        for how, arguments in (({}, []), ({}, []), ({'force_reindex': True}, ['--force-reindex'])):
            self.assertEqual(self.index(**how), [f'INDEXED {clone}' for clone in clones])
            self.assertEqual(self.given_to_chunkhound(),
                             [[str(clone), ['index', '.', *arguments], KEY] for clone in clones])
        for clone in clones:
            self.assert_clean(clone)
            self.assertEqual((clone / '.chunkhound.json').read_text(), '')

    def test_the_conductor_alone_gets_its_index_too(self):
        clone = self.make_clone('conductor')
        self.has_chunkhound(CONDUCTOR=clone)
        self.assertEqual(self.index(), [f'INDEXED {clone}'])
        self.assert_clean(clone)

    def test_switched_off_nothing_runs_and_nothing_is_written(self):
        clone = self.one_clone()
        exclude = (clone / '.git' / 'info' / 'exclude').read_text()
        for table in (self.cfg['agent_tools'], self.cfg['agent_tools']['chunkhound']):
            table['enabled'] = False
            self.assertEqual((self.index(), self.given_to_chunkhound()), ([], []))
            table['enabled'] = True
        self.assertEqual((clone / '.git' / 'info' / 'exclude').read_text(), exclude)
        self.assertFalse(Path(self.cfg['state_dir']).exists())

    def test_the_lines_for_git_are_added_once_to_what_is_there(self):
        for name, there, after in (('full', '*.log', f'*.log\n{LINES}'), ('empty', '', LINES),
                                   ('half', '.chunkhound/\n', LINES), ('both', f'{LINES}*.log', f'{LINES}*.log')):
            with self.subTest(name):
                clone = self.make_clone(name)
                exclude = clone / '.git' / 'info' / 'exclude'
                exclude.write_text(there)
                self.has_chunkhound(DEVELOPER=clone)
                self.assertEqual(self.index() + self.index(), [f'INDEXED {clone}'] * 2)
                self.assertEqual(exclude.read_text(), after)
                self.assert_clean(clone)

    def test_a_working_tree_beside_its_repository_and_a_repository_without_the_info_folder(self):
        clone, beside = self.make_clone('one'), self.folder / 'beside'
        (clone / '.git' / 'info' / 'exclude').unlink()
        (clone / '.git' / 'info').rmdir()
        self.git(clone, 'worktree', 'add', '--quiet', str(beside))
        self.has_chunkhound(DEVELOPER=beside)
        self.assertEqual(self.index(), [f'INDEXED {beside}'])
        self.assert_clean(beside)

    def test_where_git_would_not_ignore_it_no_index_is_made_and_the_next_clone_gets_its_own(self):
        next_clone = self.make_clone('next')
        database = '!.chunkhound/\n.chunkhound/*\n!.chunkhound/db/\n'
        for taken_in in ('!.chunkhound/\n', '!.chunkhound.json\n', '!.chunkhound*\n', database,
                         f'{database}.chunkhound/db/*\n!.chunkhound/db/chunks.db\n'):
            with self.subTest(taken_in):
                clone = self.make_clone(f'back{len(taken_in)}', gitignore=taken_in)
                self.has_chunkhound(DEVELOPER=clone, REVIEWER=next_clone)
                self.assertEqual(self.index(), [
                    f'NOT_INDEXED {clone}: git would not ignore what ChunkHound leaves there', f'INDEXED {next_clone}'])
                self.assertEqual([folder for folder, *_ in self.given_to_chunkhound()], [str(next_clone)])
                self.assertEqual(self.git(clone, 'status', '--porcelain'), '')

    def test_what_is_no_clone_is_passed_over(self):
        """Also a folder inside another repository, which git finds from there."""
        clone = self.make_clone('one')
        (clone / 'inside').mkdir()
        self.has_chunkhound(DEVELOPER='', DEVELOPER_HARD=clone / 'inside', REVIEWER=self.folder / 'none',
                            FILTER=clone)
        self.assertEqual(self.index(), [
            'NOT_INDEXED developer: clones.developer is empty',
            f'NOT_INDEXED {clone}/inside: git finds no clone there',
            f'NOT_INDEXED {self.folder}/none: git finds no clone there', f'INDEXED {clone}'])

    def test_roles_that_share_a_clone_share_its_index_and_its_mark(self):
        clone, link = self.make_clone('one'), self.folder / 'link'
        link.symlink_to(clone)
        self.has_chunkhound(DEVELOPER=clone, REVIEWER=link, FILTER=f'{clone}/')
        self.other_chunkhound(WITH_ERRORS)
        self.assertEqual(self.index(), [f'INDEX_HAS_GAPS {clone}: {NO_ZERO}; {HAS_GAPS}'])
        self.assertEqual(len(self.given_to_chunkhound()), 1)
        self.other_chunkhound()
        self.has_chunkhound(REVIEWER=link)
        self.assertEqual(self.index(), [f'INDEX_HAS_GAPS {clone}: an earlier run did not end well; {HAS_GAPS}'])

    def test_a_clone_whose_real_name_is_no_utf_8_stops_nothing(self):
        clone, link, beside = (self.folder / name for name in (os.fsdecode(b'one\xff'), 'link', 'beside'))
        try:
            clone.mkdir()
        except OSError:
            self.skipTest('this machine makes no such folder')
        self.make_clone(clone.name)
        link.symlink_to(clone)
        self.git(clone, 'worktree', 'add', '--quiet', str(beside))      # its git folder is in the one of the clone
        self.has_chunkhound(DEVELOPER=link, REVIEWER=beside)
        self.assertEqual(self.index(), [f'INDEXED {self.folder}/one\\xff', f'INDEXED {beside}'])
        self.assertEqual([folder for folder, *_ in self.given_to_chunkhound()], [str(clone), str(beside)])
        self.assert_clean(clone)

    def test_an_index_with_gaps_stays_one_until_a_forced_run_ends_without_a_fault(self):
        clone, next_clone = self.one_clone(), self.make_clone('next')
        self.has_chunkhound(DEVELOPER=clone, REVIEWER=next_clone)
        for what, fault, reason in (
                ('files with errors', {'printed': WITH_ERRORS}, NO_ZERO),
                ('skipped files', {'printed': WITH_TIMEOUT}, SKIPPED),
                ('both', {'printed': WITH_TIMEOUT.replace('Errors: 0', 'Errors: 1')}, f'{NO_ZERO}; {SKIPPED}'),
                ('a failure', {'status': 3}, 'ChunkHound ended with exit status 3'),
                ('no summary', {'printed': ''}, NO_ZERO)):
            with self.subTest(what):
                has_gaps = [f'INDEX_HAS_GAPS {clone}: {reason}; {HAS_GAPS}', f'INDEXED {next_clone}']
                in_this_clone = f'if os.getcwd() != {str(clone)!r}: print({COMPLETE!r}); sys.exit()'
                self.other_chunkhound(**fault, then=in_this_clone)
                self.assertEqual(self.index(), has_gaps)
                self.other_chunkhound()
                for _ in range(2):
                    self.assertEqual(self.index()[0], f'INDEX_HAS_GAPS {clone}: an earlier run did not end well; '
                                     f'{HAS_GAPS}')
                self.other_chunkhound(**fault, then=in_this_clone)
                self.assertEqual(self.index(force_reindex=True), has_gaps)
                self.other_chunkhound()
                self.assertEqual(self.index(force_reindex=True)[0], f'INDEXED {clone}')
                self.assertEqual(self.index()[0], f'INDEXED {clone}')

    def test_a_run_that_ends_well_marks_the_clone_with_a_provider_until_chunkhound_fails(self):
        clone = self.one_clone()
        for what, run, line, is_marked in (
                ('files with errors', {'printed': WITH_ERRORS}, 'INDEX_HAS_GAPS', False), ('well', {}, 'INDEXED', True),
                ('errors after it', {'printed': WITH_ERRORS}, 'INDEX_HAS_GAPS', True),
                ('over its time', {'then': f'time.sleep({LONG})'}, 'INDEX_HAS_GAPS', True),
                ('a failure', {'status': 3}, 'INDEX_HAS_GAPS', False),
                ('a failure again', {'status': 3}, 'INDEX_HAS_GAPS', False), ('well again', {}, 'INDEXED', True)):
            with self.subTest(what), mock.patch('shared.chunkhound.run_chunkhound.CHUNKHOUND_INDEX_TIMEOUT_SECONDS',
                                                1 if 'then' in run else LONG):
                self.other_chunkhound(**run)
                self.assertEqual(self.index(force_reindex=True)[0].split()[0], line)
                self.assertEqual(is_marked_with_provider(str(clone)), is_marked)

    def test_only_a_summary_without_errors_is_one(self):
        for written in (COMPLETE, 'Errors: 0 files', '  Errors: 0 files\r\n', COMPLETE * 2):
            self.assertTrue(reports_no_errors(written.encode()), written)
        for written in ('', WITH_ERRORS, 'Errors: 10 files', COMPLETE + WITH_ERRORS, WITH_ERRORS + COMPLETE,
                        'Errors: none files', 'Errors: files', 'Errors: 0', 'Errors: 0 files were read',
                        COMPLETE + 'Errors: ?'):
            self.assertFalse(reports_no_errors(written.encode()), written)

    def test_only_the_line_of_the_summary_says_how_many_files_were_skipped(self):
        for written, skipped in ((WITH_TIMEOUT, 12), ('  Timeout: 3 files\r\n', 3), (COMPLETE, 0), ('', 0),
                                 ('x Timeout: 3 files', 0), ('Timeout: 3 files x', 0), ('Timeout: x files', 0)):
            with self.subTest(written):
                self.assertEqual(count_files_skipped_for_time_limit(written.encode()), skipped)

    def test_the_summary_counts_on_either_stream(self):
        clone = self.one_clone()
        self.other_chunkhound('', then=f'print({COMPLETE!r}, file=sys.stderr)')
        self.assertEqual(self.index(), [f'INDEXED {clone}'])

    def test_with_pythonsafepath_the_index_is_complete_and_chunkhound_gets_the_variable_too(self):
        clone = self.one_clone()
        self.other_chunkhound(then="if os.environ.get('PYTHONSAFEPATH') != 'yes': sys.exit(4)")
        with mock.patch.dict(os.environ, {'PYTHONSAFEPATH': 'yes'}):
            self.assertEqual(self.index(), [f'INDEXED {clone}'])

    def test_an_index_that_never_ends_is_ended_and_has_gaps(self):
        clone = self.one_clone()
        with open(self.folder / 'runs', 'w') as runs:
            self.other_chunkhound(then=f"""runs = open({runs.name!r})
fcntl.flock(runs, fcntl.LOCK_EX)
time.sleep({LONG})""")
            began = time.monotonic()
            with mock.patch('shared.chunkhound.run_chunkhound.CHUNKHOUND_INDEX_TIMEOUT_SECONDS', 1):
                self.assertEqual(self.index(), [f'INDEX_HAS_GAPS {clone}: ChunkHound did not end within 1 s; '
                                                f'{HAS_GAPS}'])
            fcntl.flock(runs, fcntl.LOCK_EX | fcntl.LOCK_NB)        # an error while the program still runs
        self.assertLess(time.monotonic() - began, LONG / 2)     # so it did not end by itself
        self.assertEqual(len(self.given_to_chunkhound()), 1)

    def test_a_chunkhound_that_is_missing_or_cannot_start_is_named(self):
        clone = self.one_clone()
        self.program.write_text('#!/no/such/program\n')
        self.assertEqual(self.index(), [f'INDEX_HAS_GAPS {clone}: ChunkHound could not be started; {HAS_GAPS}'])
        self.program.unlink()
        missing = f'NOT_INDEXED {clone}: chunkhound is not installed here, or not on PATH'
        self.assertEqual(self.index(), [f'{missing}; {HAS_GAPS}'])
        path_of_gaps_mark(clone).unlink()
        self.assertEqual(self.index() + self.index(), [missing] * 2)       # no run touched it, so it has no new gaps

    def test_where_the_kit_cannot_write_its_own_files_the_clone_is_passed_over(self):
        """A folder stands where a file belongs, or a file where a folder does: that stops root too."""
        clone, next_clone = self.make_clone('one'), self.make_clone('next')
        self.has_chunkhound(DEVELOPER=clone, REVIEWER=next_clone)
        exclude = clone / '.git' / 'info' / 'exclude'
        exclude.unlink()
        lock, mark = Path(state_path(self.cfg, str(clone), '.lock')), path_of_gaps_mark(clone)
        for what, in_the_way, has_gaps in (('the lock', lock, False), ('the lines for git', exclude, False),
                                           ('the mark', mark, True)):
            with self.subTest(what):
                in_the_way.mkdir(parents=True)
                passed_over, next_line = self.index()
                self.assertRegex(passed_over, rf'^NOT_INDEXED {clone}: \[Errno \d+\] ')
                self.assertEqual((passed_over.endswith(f'; {HAS_GAPS}'), next_line),
                                 (has_gaps, f'INDEXED {next_clone}'))
                self.assertEqual([folder for folder, *_ in self.given_to_chunkhound()], [str(next_clone)])
                in_the_way.rmdir()
        Path(self.cfg['state_dir'], 'chunkhound').rename(self.folder / 'away')
        Path(self.cfg['state_dir'], 'chunkhound').touch()
        self.assertEqual([line.split(':')[0] for line in self.index()],
                         [f'NOT_INDEXED {clone}', f'NOT_INDEXED {next_clone}'])

    def test_a_second_command_passes_over_an_index_that_is_being_made(self):
        clone, next_clone = self.make_clone('one'), self.make_clone('next')
        self.has_chunkhound(DEVELOPER=clone, REVIEWER=next_clone)
        with index_locked(self.cfg, str(clone)):
            self.assertEqual(self.index(), [f'NOT_INDEXED {clone}: another command of the kit makes this index now',
                                            f'INDEXED {next_clone}'])
        self.assertEqual(self.index(), [f'INDEXED {clone}', f'INDEXED {next_clone}'])

    def start_index(self, limit):
        """A command of the kit, which the test ends by this handle only."""
        command = subprocess.Popen([sys.executable, '-c', INDEX, json.dumps(self.cfg), str(limit)], cwd=KIT_FOLDER,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(command.wait, LONG)
        self.addCleanup(command.kill)
        return command

    def wait_until(self, is_so):
        end = time.monotonic() + LONG / 2       # by itself no stand-in ends so soon
        while not is_so():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.01)

    def is_locked(self, file):
        """Whether a program that has locked it still runs."""
        with open(file, 'a') as opened:
            try:
                fcntl.flock(opened, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
        return False

    def chunkhound_starts_another(self, then='', **how):
        """The files that the two lock while they run."""
        files = [self.folder / name for name in ('first', 'other')]
        for file in files:
            file.unlink(missing_ok=True)
        self.other_chunkhound(then=STARTS_ANOTHER.format(first=str(files[0]), other=str(files[1])) + then, **how)
        return files

    def test_a_command_that_is_killed_leaves_the_mark_and_its_chunkhound_goes_on_with_the_lock(self):
        """Nobody reads any more what the command would have got, and a pipe takes less than ChunkHound writes then.
        What started ChunkHound has a session of its own: no signal to the command's group or session reaches it."""
        clone, go_on, done = self.one_clone(), self.folder / 'go-on', self.folder / 'done'
        lock = state_path(self.cfg, str(clone), '.lock')
        self.other_chunkhound(then=f"""end = time.monotonic() + {LONG}
while not os.path.exists({str(go_on)!r}) and time.monotonic() < end: time.sleep(0.01)
for stream in (sys.stdout, sys.stderr): print('x' * 1_000_000, file=stream, flush=True)
files = ['/dev/fd/' + number for number in os.listdir('/dev/fd')]
has_lock = any(os.path.exists(file) and os.path.samefile(file, {lock!r}) for file in files)
with open({str(done)!r}, 'w') as file: json.dump([has_lock, os.getsid(os.getppid()) == os.getppid()], file)""")
        self.addCleanup(go_on.touch)
        command = self.start_index(LONG)
        self.wait_until(self.given.exists)
        command.kill()
        command.wait(LONG)
        self.assertTrue(path_of_gaps_mark(clone).exists())
        self.assertEqual(self.index(), [f'NOT_INDEXED {clone}: another command of the kit makes this index now'])
        self.assertEqual(len(self.given_to_chunkhound()), 1)
        go_on.touch()
        self.wait_until(lambda: not self.is_locked(lock))
        self.assertEqual(json.loads(done.read_text()), [True, True])
        self.assertEqual(self.index(), [f'INDEX_HAS_GAPS {clone}: an earlier run did not end well; {HAS_GAPS}'])

    def test_when_the_command_is_killed_chunkhound_is_ended_with_its_group_when_its_time_is_over(self):
        clone, lock = self.one_clone(), state_path(self.cfg, str(self.folder / 'one'), '.lock')
        files = self.chunkhound_starts_another(f'time.sleep({LONG})')
        command = self.start_index(limit=4)
        self.wait_until(lambda: files[0].exists() and files[0].read_text())
        command.kill()
        command.wait(LONG)
        self.assertEqual([self.is_locked(file) for file in (lock, *files)], [True] * 3)
        self.wait_until(lambda: not any(map(self.is_locked, (lock, *files))))
        self.assertTrue(path_of_gaps_mark(clone).exists())

    def test_ctrl_c_ends_chunkhound_with_its_group_at_once_and_leaves_the_mark(self):
        clone, lock = self.one_clone(), state_path(self.cfg, str(self.folder / 'one'), '.lock')
        files = self.chunkhound_starts_another(f'time.sleep({LONG})')
        command = self.start_index(LONG)
        self.wait_until(lambda: files[0].exists() and files[0].read_text())
        command.send_signal(signal.SIGINT)
        self.assertEqual(command.wait(LONG / 2), -signal.SIGINT)
        self.wait_until(lambda: not any(map(self.is_locked, (lock, *files))))
        self.assertTrue(path_of_gaps_mark(clone).exists())

    def test_what_chunkhound_started_is_ended_with_it_however_it_ends(self):
        clone = self.one_clone()
        for how, line in (({}, f'INDEXED {clone}'),
                          ({'status': 3}, f'INDEX_HAS_GAPS {clone}: ChunkHound ended with exit status 3; {HAS_GAPS}'),
                          ({'then': f'time.sleep({LONG})'},
                           f'INDEX_HAS_GAPS {clone}: ChunkHound did not end within 2 s; {HAS_GAPS}')):
            with self.subTest(line):
                files = self.chunkhound_starts_another(**how)
                with mock.patch('shared.chunkhound.run_chunkhound.CHUNKHOUND_INDEX_TIMEOUT_SECONDS',
                                2 if 'then' in how else LONG):
                    began = time.monotonic()
                    self.assertEqual(self.index(), [line])
                self.assertLess(time.monotonic() - began, LONG / 2)
                self.wait_until(lambda: not any(map(self.is_locked, files)))

    def test_a_fault_between_the_start_of_chunkhound_and_the_wait_for_it_ends_it_too(self):
        clone, program = self.one_clone(), self.folder / 'python'
        silent = shlex.join([sys.executable, '-I', '-c', f'import time; time.sleep({LONG})'])
        self.program.write_text(f'#!/bin/sh\nexec {silent}\n')     # one that writes would end with its closed pipe
        faulty = shlex.join([sys.executable, '-c', CANNOT_WATCH])
        program.write_text(f'#!/bin/sh\nshift 3\nexec {faulty} "$@"\n')     # without the kit's `-E -c` and its code
        program.chmod(0o755)
        began = time.monotonic()
        with mock.patch.object(sys, 'executable', str(program)):
            self.assertEqual(self.index(), [f'INDEX_HAS_GAPS {clone}: {NO_ANSWER}; {HAS_GAPS}'])
        self.assertLess(time.monotonic() - began, LONG / 2)
        self.assertTrue(path_of_gaps_mark(clone).exists())

    def test_the_group_is_ended_before_its_first_process_is_waited_for_and_all_is_read(self):
        """After the wait another group could have its number."""
        clone = self.make_clone('one')
        for status, answer in ((0, b'complete'), (3, b'ChunkHound ended with exit status 3')):
            self.other_chunkhound(status=status, then="print('x' * 50_000)")       # a pipe takes it all at once
            with index_locked(self.cfg, str(clone)) as lock:
                done = subprocess.run([sys.executable, '-c', CHECKS_THE_ORDER, str(LONG), str(lock.fileno()), clone],
                                      cwd=KIT_FOLDER, stdin=subprocess.PIPE, capture_output=True, timeout=LONG,
                                      pass_fds=[lock.fileno()])
            self.assertEqual((done.stdout, done.stderr), (answer, b''))

    def test_only_a_whole_answer_that_the_index_is_complete_takes_the_mark_away(self):
        clone, program = self.one_clone(), self.folder / 'keeps-the-time-limit'
        for what, script, reason in (
                ('no answer', 'exit 0', NO_ANSWER), ('half an answer', 'printf comp', 'comp'),
                ('a failure after it', 'printf complete; exit 1', NO_ANSWER), ('it cannot start', None, NO_ANSWER)):
            with self.subTest(what), mock.patch.object(sys, 'executable', str(program)):
                program.unlink(missing_ok=True)
                if script:
                    program.write_text(f'#!/bin/sh\n{script}\n')
                    program.chmod(0o755)
                self.assertEqual(self.index(force_reindex=True), [f'INDEX_HAS_GAPS {clone}: {reason}; {HAS_GAPS}'])
                self.assertTrue(path_of_gaps_mark(clone).exists())

    def test_the_lock_stays_while_a_program_that_inherited_it_runs(self):
        """Also when an exception ends the work on the index."""
        clone = str(self.make_clone('one'))
        with self.assertRaises(KeyboardInterrupt), index_locked(self.cfg, clone) as lock:
            program = subprocess.Popen([sys.executable, '-I', '-c', 'import sys; sys.stdin.read()'],
                                       stdin=subprocess.PIPE, pass_fds=[lock.fileno()])
            raise KeyboardInterrupt
        with program:
            with self.assertRaises(IndexInUse), index_locked(self.cfg, clone):
                pass
        with index_locked(self.cfg, clone):
            pass

    def test_the_mark_goes_with_its_clone_and_stays_without_the_index(self):
        clone = self.one_clone()
        self.other_chunkhound(WITH_ERRORS)
        self.index()
        self.assertEqual(self.git(clone, 'status', '--porcelain', '--ignored').splitlines(),
                         ['!! .chunkhound.json', '!! .chunkhound/'])
        self.other_chunkhound()
        shutil.rmtree(clone / '.chunkhound')
        self.assertEqual(self.index(), [f'INDEX_HAS_GAPS {clone}: an earlier run did not end well; {HAS_GAPS}'])
        shutil.rmtree(clone)
        self.make_clone('one')
        self.assertEqual(self.index(), [f'INDEXED {clone}'])

    def test_each_worktree_has_a_mark_of_its_own(self):
        clone, beside = self.one_clone(), self.folder / 'beside'
        self.git(clone, 'worktree', 'add', '--quiet', str(beside))
        self.has_chunkhound(DEVELOPER=beside)
        self.other_chunkhound(WITH_ERRORS)
        self.index()
        self.other_chunkhound()
        self.has_chunkhound(DEVELOPER=beside, REVIEWER=clone)
        self.assertEqual(self.index(), [f'INDEX_HAS_GAPS {beside}: an earlier run did not end well; {HAS_GAPS}',
                                        f'INDEXED {clone}'])
        self.git(clone, 'worktree', 'remove', '--force', str(beside))
        self.git(clone, 'worktree', 'add', '--quiet', str(beside))
        self.assertEqual(self.index(), [f'INDEXED {beside}', f'INDEXED {clone}'])

    def test_where_git_cannot_be_asked_each_clone_has_one_line(self):
        clones = [self.make_clone(name) for name in ('one', 'next')]
        self.has_chunkhound(DEVELOPER=clones[0], REVIEWER=clones[1])
        (self.program.parent / 'git').unlink()
        self.assertEqual(self.index(), [f"NOT_INDEXED {clone}: [Errno 2] No such file or directory: 'git'"
                                        for clone in clones])
