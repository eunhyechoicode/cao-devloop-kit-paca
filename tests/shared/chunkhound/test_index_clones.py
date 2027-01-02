"""ChunkHound's index in the clones, with a stand-in for ChunkHound and real clones of git."""
import contextlib
import fcntl
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from shared.chunkhound.index_clones import HAS_GAPS, index_clones
from shared.chunkhound.index_state import index_locked, is_marked_with_gaps, state_path
from shared.chunkhound.run_chunkhound import count_files_skipped_for_time_limit, reports_no_errors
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
# A command of the kit in a process of its own, which the test can end.
INDEX = '''import json, sys
from shared.chunkhound.index_clones import index_clones
index_clones(json.loads(sys.argv[1]))'''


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
        clone, link, next_clone = self.folder / os.fsdecode(b'one\xff'), self.folder / 'link', self.make_clone('next')
        try:
            clone.mkdir()
        except OSError:
            self.skipTest('this machine makes no such folder')
        self.make_clone(clone.name)
        link.symlink_to(clone)
        self.has_chunkhound(DEVELOPER=link, REVIEWER=next_clone)
        self.assertEqual(self.index(), [f'INDEXED {self.folder}/one\\xff', f'INDEXED {next_clone}'])
        self.assertEqual([folder for folder, *_ in self.given_to_chunkhound()], [str(clone), str(next_clone)])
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
        Path(state_path(self.cfg, str(clone), '.gaps')).unlink()
        self.assertEqual(self.index() + self.index(), [missing] * 2)       # no run touched it, so it has no new gaps

    def test_where_the_kit_cannot_write_its_own_files_the_clone_is_passed_over(self):
        """A folder stands where a file belongs, or a file where a folder does: that stops root too."""
        clone, next_clone = self.make_clone('one'), self.make_clone('next')
        self.has_chunkhound(DEVELOPER=clone, REVIEWER=next_clone)
        exclude = clone / '.git' / 'info' / 'exclude'
        exclude.unlink()
        lock, mark = (Path(state_path(self.cfg, str(clone), ending)) for ending in ('.lock', '.gaps'))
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

    def test_a_command_that_is_ended_in_the_middle_leaves_the_mark_and_its_chunkhound_keeps_the_lock(self):
        clone, go_on = self.one_clone(), self.folder / 'go-on'
        self.other_chunkhound(then=f"""end = time.monotonic() + {LONG}
while not os.path.exists({str(go_on)!r}) and time.monotonic() < end: time.sleep(0.01)""")
        with subprocess.Popen([sys.executable, '-c', INDEX, json.dumps(self.cfg)], cwd=KIT_FOLDER) as command:
            self.addCleanup(go_on.touch)
            while not self.given.exists():
                self.assertIsNone(command.poll())
                time.sleep(0.01)
            command.kill()
        self.assertTrue(is_marked_with_gaps(self.cfg, str(clone)))
        self.assertEqual(self.index(), [f'NOT_INDEXED {clone}: another command of the kit makes this index now'])
        self.assertEqual(len(self.given_to_chunkhound()), 1)
        go_on.touch()
        end = time.monotonic() + LONG / 2
        while 'another command' in (line := self.index()[0]) and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual(line, f'INDEX_HAS_GAPS {clone}: an earlier run did not end well; {HAS_GAPS}')
