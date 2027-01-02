"""`devloop analyst_clone`: the folder that it makes for the Analyst, the update of the clone in it, and the search.
The origin is a repository in a temporary folder, and Claude Code is not asked: its hook is run here as the settings
have it, and its files for the check are written here into a temporary home folder. semble is a stand-in: what the real
one does with its arguments and its environment is not shown here."""
import fcntl
import json
import os
import pwd
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout, suppress
from functools import partial
from io import StringIO
from pathlib import Path, PurePosixPath
from threading import Timer
from unittest import mock

from commands.analyst_folder.check_folder import check_folder
from commands.analyst_folder.clone_mark import MARK
from commands.analyst_folder.make_folder import make_folder
from commands.analyst_folder.search_clone import LONGEST_QUERY, MOST_LINES, MOST_PLACES
from commands.analyst_folder.search_server import call_tool
from commands.analyst_folder.update_clone import HEAD_LOCK, wait_for_lock
from shared.connections import (ANALYST_COMMIT_SECONDS, ANALYST_HOOK_TIMEOUT_SECONDS, ANALYST_SEARCH_TIMEOUT_SECONDS,
                                ANALYST_UPDATE_TIMEOUT_SECONDS)
from shared.kit_folder import KIT_FOLDER as ROOT

LAUNCHER = ROOT / 'bin' / 'devloop'
# The same command with other limits: the seconds for all of it, and those of them that are kept to read the commit.
WITH_LIMITS = '''import sys
from commands.analyst_folder import update_clone
update_clone.ANALYST_UPDATE_TIMEOUT_SECONDS, update_clone.ANALYST_COMMIT_SECONDS = {}, {}
from commands.analyst_clone import main
main()
'''
# The same command with one step that fails, with words that must not be shown.
WITH_A_FAILURE = '''from unittest import mock
from commands.analyst_clone import main
with mock.patch({!r}, side_effect={}('words about semble')):
    main()
'''
# A git that first does what the test says, for the one command that it names or for `any`.
OTHER_GIT = '''#!/bin/sh
for word; do case $word in {command}) {first} ;; esac; done
exec '{git}' "$@"
'''
# A semble that writes down what it is given, with these variables only, and then does what the test says.
OTHER_SEMBLE = '''import fcntl, json, os, subprocess, sys, time
with open({given!r}, 'a') as file:
    print(json.dumps([sys.argv[1:], os.getcwd(), os.listdir(), {{name: os.environ.get(name) for name in {names}}}]),
          file=file)
{then}
'''
# All that the tests may start by its name; the last three are for `git submodule`, which is a script.
PROGRAMS = ('git', 'sh', 'sleep', 'touch', 'basename', 'sed', 'uname')
LONG = 60       # seconds that a slow git or semble takes: no test may last so long


class AnalystCloneCase(unittest.TestCase):
    LEADS_ELSEWHERE = {'HF_HUB_OFFLINE': '0', **dict.fromkeys((
        'SEMBLE_MODEL_NAME', 'SEMBLE_SPARSE_MODEL_NAME', 'SEMBLE_CACHE_LOCATION', 'XDG_CACHE_HOME', 'HF_HOME',
        'HF_HUB_CACHE', 'HF_ENDPOINT', 'HTTPS_PROXY', 'PYTHONPATH'), '/elsewhere')}

    def setUp(self):
        self.home = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.home)
        self.bin, self.given = self.home / 'programs', self.home / 'given'
        self.bin.mkdir()
        for name in PROGRAMS:
            (self.bin / name).symlink_to(shutil.which(name))
        self.other_semble(self.prints(('code.py', 1, 1)))
        # The PATH has nothing of the login's: a semble of this machine is not found, whatever happens to the stand-in.
        self.env = {'HOME': str(self.home), 'PATH': str(self.bin), 'GIT_CONFIG_NOSYSTEM': '1',
                    **{f'GIT_{who}_{what}': 'x@example.com' for who in ('AUTHOR', 'COMMITTER')
                       for what in ('NAME', 'EMAIL')}}
        self.origin, self.team = self.home / 'origin.git', self.home / 'team'
        self.git(self.home, 'init', '--quiet', '--bare', '--initial-branch=trunk', str(self.origin))
        self.git(self.home, 'clone', '--quiet', str(self.origin), str(self.team))
        self.first = self.push_commit('one', {'code.py': 'one', 'folder/more.py': 'one', '.gitignore': '*.log\n'})
        self.folder = self.home / 'analyst'
        self.clone = self.folder / 'clone'

    def git(self, folder, *args):
        return subprocess.run(['git', *args], cwd=folder, env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def push_commit(self, message, files, branch='trunk'):
        for name, text in files.items():
            (self.team / name).parent.mkdir(exist_ok=True)
            (self.team / name).write_text(text)
        self.git(self.team, 'add', '.')
        self.git(self.team, 'commit', '--quiet', '-m', message)
        self.git(self.team, 'push', '--quiet', 'origin', f'HEAD:refs/heads/{branch}')
        return self.git(self.team, 'rev-parse', 'HEAD')

    def start(self, *args, limits=None, failure=None, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, **env):
        program = [LAUNCHER, 'analyst_clone']
        if limits:
            program = ['-c', WITH_LIMITS.format(*limits)]
        if failure:
            program = ['-c', WITH_A_FAILURE.format(*failure)]
        return subprocess.Popen([sys.executable, *program, *map(str, args)], cwd=ROOT, env=self.env | env, text=True,
                                stdin=stdin, stdout=stdout, stderr=subprocess.PIPE)

    def other_semble(self, then):
        code = self.home / 'semble.py'
        code.write_text(OTHER_SEMBLE.format(given=str(self.given), names=['HOME', *self.LEADS_ELSEWHERE], then=then))
        python = shlex.join([sys.executable, '-I', str(code)])      # its path may have a space, which `#!` cannot have
        (self.bin / 'semble').write_text(f'#!/bin/sh\nexec {python} "$@"\n')
        (self.bin / 'semble').chmod(0o755)

    def prints(self, *places):
        """With a content that the answer must not have."""
        return f"""print({json.dumps({'query': 'x', 'results': [
            {'file_path': str(path), 'start_line': first, 'end_line': last, 'score': 0.5, 'content': 'of semble'}
            for path, first, last in places]})!r})"""

    def given_to_semble(self):
        """For each start: [arguments, working folder, what is in it, variables]."""
        return [json.loads(line) for line in self.given.read_text().splitlines()] if self.given.exists() else []

    def make(self, **how):
        """What it says of semble."""
        done = self.start('make', '--repository', self.origin, '--folder', self.folder, **how)
        out, err = done.communicate()
        self.assertEqual((done.returncode, out), (0, f'MADE {self.folder}\n'), err)
        return [line for line in err.splitlines() if 'semble' in line]

    def line_of(self, update):
        """What the Analyst gets. Each git of the update has its standard error, so this waits for every one of them."""
        out, err = update.communicate(timeout=LONG / 2)
        self.assertEqual((update.returncode, out.count('\n')), (0, 1), err)
        return out

    def update(self, folder=None, **how):
        return self.line_of(self.start('update', '--folder', folder or self.folder, **how))

    def other_git(self, command, first, folder='bin'):
        """The PATH with a git that does `first` before it does this command."""
        program = self.home / folder / 'git'
        program.parent.mkdir(exist_ok=True)
        program.write_text(OTHER_GIT.format(command=command, first=first, git=shutil.which('git')))
        program.chmod(0o755)
        return f"{program.parent}:{self.env['PATH']}"

    def assert_clone_is_whole_at(self, commit):
        self.assertEqual(self.git(self.clone, 'rev-parse', 'HEAD'), commit)
        self.assertEqual(self.git(self.clone, 'status', '--porcelain', '--ignored'), '')
        self.git(self.clone, 'fsck')


class UpdateTest(AnalystCloneCase):
    def setUp(self):
        super().setUp()
        self.make()

    def change_the_clone(self):
        (self.clone / 'code.py').write_text('changed')
        (self.clone / 'folder' / 'more.py').unlink()
        for name in ('new.py', 'ignored.log', 'new/new.py'):
            (self.clone / name).parent.mkdir(exist_ok=True)
            (self.clone / name).write_text('extra')
        self.git(self.clone, 'init', '--quiet', 'inner')
        (self.clone / 'inner' / 'code.py').write_text('extra')

    def test_it_brings_the_clone_to_the_newest_commit_and_names_it(self):
        self.git(self.team, 'tag', 'trunk')         # the origin has a tag with the name of the branch
        self.git(self.team, 'push', '--quiet', 'origin', 'refs/tags/trunk')
        second = self.push_commit('two', {'code.py': 'two'})
        self.assertEqual(self.update(),
                         f'The code in clone/ is at commit {second}, the newest one of the branch trunk.\n')
        self.assert_clone_is_whole_at(second)
        self.assertEqual((self.clone / 'code.py').read_text(), 'two')

    def test_it_follows_the_origin_to_another_default_branch(self):
        """The new name is one that git cannot have beside the old one."""
        self.git(self.origin, 'branch', '-m', 'trunk', 'trunk/next')
        second = self.push_commit('two', {'code.py': 'two'}, branch='trunk/next')
        self.push_commit('three', {'code.py': 'three'}, branch='other')
        self.assertIn(f'at commit {second}, the newest one of the branch trunk/next.', self.update())
        self.assert_clone_is_whole_at(second)

    def test_the_name_of_the_branch_may_have_a_space_that_git_allows(self):
        self.git(self.origin, 'branch', '-m', 'trunk', 'release\u00a0branch')
        second = self.push_commit('two', {'code.py': 'two'}, branch='release\u00a0branch')
        self.assertIn(f'at commit {second}, the newest one of the branch release\u00a0branch.', self.update())

    def test_what_was_changed_in_the_clone_is_gone(self):
        second = self.push_commit('two', {'code.py': 'two'})
        self.change_the_clone()
        self.assertIn(second, self.update())
        self.assert_clone_is_whole_at(second)

    def test_it_is_gone_too_when_the_origin_cannot_be_reached(self):
        self.push_commit('two', {'code.py': 'two'})
        self.origin.rename(self.home / 'away')
        self.change_the_clone()
        self.assertEqual(self.update(), f'The code in clone/ may be old: it is from commit {self.first}. The update '
                         'failed: git ls-remote ended with exit status 128.\n')
        self.assert_clone_is_whole_at(self.first)

    def test_what_was_put_into_the_folder_of_a_submodule_is_gone(self):
        folders = 'lib', 'lib\rv1'
        for folder in folders:
            self.git(self.team, '-c', 'protocol.file.allow=always', 'submodule', 'add', str(self.origin), folder)
        self.push_commit('two', {'code.py': 'two'})
        self.update()
        third = self.push_commit('three', {'code.py': 'three'})
        for origin_is_there in (True, False):
            with self.subTest(origin_is_there=origin_is_there):
                for folder in folders:
                    (self.clone / folder / 'extra.py').write_text('extra')
                    (self.clone / folder / 'extra.log').write_text('extra')
                if not origin_is_there:
                    self.origin.rename(self.home / 'away')
                self.assertIn(f'commit {third}', self.update())
                self.assertEqual([file for folder in folders for file in (self.clone / folder).iterdir()], [])

    def test_the_reading_of_the_commit_after_a_failure_ends_at_the_limit_too(self):
        self.origin.rename(self.home / 'away')
        line = self.update(limits=(3, 1), PATH=self.other_git('rev-parse', f'sleep {LONG}'))
        self.assertIn('may be old: its commit could not be read. The update failed: git ls-remote ended', line)

    def test_it_ends_at_the_limit_with_every_git_that_it_started(self):
        self.push_commit('two', {'code.py': 'two'})
        for command in ('ls-remote', 'fetch'):
            with self.subTest(command):
                line = self.update(limits=(4, 1), PATH=self.other_git(command, f'sleep {LONG}'))
                self.assertIn(f'may be old: it is from commit {self.first}.', line)
                self.assertIn(f'git {command} took too long', line)

    def test_all_of_an_update_has_one_limit(self):
        """Each git has time enough here, and all of them together have not."""
        self.push_commit('two', {'code.py': 'two'})
        line = self.update(limits=(5, 2.5), PATH=self.other_git('--git-dir=*', 'sleep 1'))
        self.assertRegex(line, f'may be old: it is from commit {self.first}. .* took too long')

    def test_after_a_checkout_that_was_cut_off_the_next_update_leaves_the_clone_whole(self):
        second = self.push_commit('two', {'code.py': 'two', 'new.py': 'two'})
        half = f'touch .git/index.lock .git/HEAD.lock .git/objects/pack/tmp_pack_x; echo two > new.py; sleep {LONG}'
        line = self.update(limits=(4, 1), PATH=self.other_git('read-tree', half))
        self.assertIn(f'from commit {self.first}. The update failed: git read-tree took too long, and some files may '
                      'be from the newer commit already.', line)
        self.assertIn(second, self.update())
        self.assert_clone_is_whole_at(second)
        self.assertEqual(list(self.clone.glob('.git/objects/pack/tmp_*')), [])

    def test_two_at_the_same_time(self):
        second = self.push_commit('two', {f'{number}.py': 'two' for number in range(200)})
        for update in [self.start('update', '--folder', self.folder) for _ in range(2)]:
            self.assertIn(f'at commit {second}', self.line_of(update))
        self.assert_clone_is_whole_at(second)

    def test_without_the_lock_it_names_the_commit_after_the_wait(self):
        second = self.push_commit('two', {'code.py': 'two'})
        with open(self.clone / MARK, 'rb') as other_update:
            fcntl.flock(other_update, fcntl.LOCK_EX)
            waiting = self.start('update', '--folder', self.folder, limits=(5, 1))
            time.sleep(2)
            self.git(self.clone, 'fetch', '--quiet', 'origin')
            self.git(self.clone, 'checkout', '--quiet', '--detach', second)
            self.assertEqual(self.line_of(waiting), f'The code in clone/ may be old: it is from commit {second}. The '
                             'update failed: another update did not end in time.\n')

    def test_no_other_update_moves_the_clone_between_the_reading_of_the_commit_and_the_line(self):
        """The first one is about to move HEAD when the wait of the second one is over. It goes on when the second one
        has read the commit, or after 3 seconds; and that one then gives the first one a second to move HEAD."""
        second = self.push_commit('two', {'code.py': 'two'})
        moves, read, git = self.home / 'moves', self.home / 'read', shutil.which('git')
        first = self.start('update', '--folder', self.folder, PATH=self.other_git(
            'update-ref', f"touch '{moves}'; for i in 1 2 3 4 5 6; do [ -e '{read}' ] || sleep 0.5; done"))
        while not moves.exists() and first.poll() is None:
            time.sleep(0.05)
        line = self.update(limits=(8, 7), PATH=self.other_git(
            'rev-parse', f"commit=$('{git}' \"$@\"); touch '{read}'; sleep 1; echo $commit; exit", folder='bin2'))
        self.assertEqual(line, f'The code in clone/ may be old: it is from commit {second}. The update failed: another '
                         'update did not end in time.\n')
        self.assertIn(f'at commit {second}', self.line_of(first))

    def test_the_clone_stays_at_the_commit_until_the_line_is_printed(self):
        """The update cannot get rid of its line here, as the pipe is full."""
        self.origin.rename(self.home / 'away')
        read, (reads, writes) = self.home / 'read', os.pipe()
        os.set_blocking(writes, False)
        with suppress(BlockingIOError):
            while True:
                os.write(writes, b'x')
        os.set_blocking(writes, True)
        update = self.start('update', '--folder', self.folder, stdout=writes,
                            PATH=self.other_git('rev-parse', f"touch '{read}'"))
        os.close(writes)
        while not read.exists() and update.poll() is None:
            time.sleep(0.05)
        time.sleep(1)
        with open(self.clone / HEAD_LOCK) as other_update, self.assertRaises(BlockingIOError):
            fcntl.flock(other_update, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with open(reads) as printed:
            self.assertIn(f'from commit {self.first}.', printed.read())
        update.communicate()

    def test_a_hook_that_is_ended_leaves_no_git(self):
        started = self.home / 'started'
        update = self.start('update', '--folder', self.folder,
                            PATH=self.other_git('fetch', f"touch '{started}'; sleep {LONG}"))
        while not started.exists() and update.poll() is None:
            time.sleep(0.05)
        update.send_signal(signal.SIGTERM)
        self.assertEqual(update.communicate(timeout=LONG / 2)[0], '')

    def test_a_folder_that_make_did_not_make_stays_as_it_is(self):
        self.change_the_clone()
        shutil.copytree(self.folder, self.home / 'copy')
        self.git(self.home, 'clone', '--quiet', str(self.clone), str(self.home / 'other' / 'clone'))
        (self.home / 'link').mkdir()
        (self.home / 'link' / 'clone').symlink_to(self.team)
        (self.team / 'code.py').write_text('work of the team')
        before = self.all_files()
        for folder in (self.team, self.clone, self.clone / 'folder', self.home / 'copy', self.home / 'other',
                       self.home / 'link', self.home / 'missing'):
            with self.subTest(folder.name):
                self.assertIn('was not updated and may be old', self.update(folder))
                self.assertEqual(self.all_files(), before)

    def all_files(self):
        return {path: (path.lstat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
                for path in self.home.rglob('*')}

    def test_it_reaches_no_other_repository(self):
        """Not one that the environment names, and not the one around a clone that is broken."""
        (self.team / 'code.py').write_text('work of the team')
        self.git(self.team, 'add', '.')
        self.update(GIT_DIR=str(self.team / '.git'), GIT_WORK_TREE=str(self.team),
                    GIT_INDEX_FILE=str(self.team / '.git' / 'index'))
        self.assertEqual(self.git(self.team, 'status', '--porcelain'), 'M  code.py')
        self.folder.rename(self.team / 'analyst')
        self.folder.symlink_to(self.team / 'analyst')
        (self.team / 'analyst' / 'clone' / MARK).write_bytes(os.fsencode(self.team / 'analyst' / 'clone'))
        (self.clone / '.git' / 'HEAD').unlink()
        self.assertIn('its commit could not be read', self.update())
        self.assertEqual((self.team / 'code.py').read_text(), 'work of the team')


class MakeTest(AnalystCloneCase):
    DENIED = """
        Bash PowerShell Monitor Edit Write NotebookEdit EnterWorktree WebFetch WebSearch Read(//**/.env)
        Read(//**/.env.*) Read(//**/*.pem) Read(//**/*.key) Read(//**/*.p12) Read(//**/*.pfx) Read(//**/*.secret)
        Read(//**/start-secret) Read(//**/id_rsa) Read(//**/id_dsa) Read(//**/id_ecdsa) Read(//**/id_ed25519)
        Read(//**/.netrc) Read(//**/.git-credentials) Read(//**/.git/config) Read(//**/.npmrc) Read(//**/.pypirc)
        Read(//**/.mcp.json) Read(//**/gh-app-token.json) Read(~/.ssh/**) Read(~/.gnupg/**) Read(~/.aws/**)
        Read(~/.azure/**) Read(~/.kube/**) Read(~/.docker/**) Read(~/.config/devloop/**) Read(~/.config/gh/**)
        Read(~/.config/gcloud/**) Read(~/.config/git/credentials) Read(~/.claude.json)
        Read(~/.claude/.credentials.json) Read(~/.claude/settings.json) Read(~/.codex/auth.json) Read(//proc/**)
        """.split()

    def settings(self):
        return json.loads((self.folder / '.claude' / 'settings.json').read_text())

    def test_it_refuses_a_folder_with_something_in_it(self):
        self.folder.mkdir()
        (self.folder / 'notes').write_text('mine')
        done = self.start('make', '--repository', self.origin, '--folder', self.folder)
        self.assertIn('REFUSED', done.communicate()[1])
        self.assertEqual((done.returncode, [path.name for path in self.folder.iterdir()]), (1, ['notes']))

    def test_it_refuses_a_path_in_which_claude_code_would_put_a_variable(self):
        """In .mcp.json: the path of the folder, or the one of Python. No git is started."""
        folder = self.home / 'analyst-${USER}' / 'folder'
        out, err = self.start('make', '--repository', self.origin, '--folder', folder).communicate()
        self.assertEqual((out, err.count('\n'), folder.parent.exists()), ('', 1, False), err)
        self.assertIn(f'REFUSED {folder} ', err)
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch('sys.executable', '/opt/${VERSION}/python3'), \
                self.assertRaisesRegex(SystemExit, r'REFUSED /opt/\$\{VERSION\}/python3 '):
            make_folder(str(self.origin), self.folder)
        self.assertFalse(self.folder.exists())

    def test_after_a_clone_that_failed_it_can_be_tried_again(self):
        done = self.start('make', '--repository', self.home / 'missing', '--folder', self.folder)
        self.assertIn('FAILED git clone', done.communicate()[1])
        self.assertEqual(done.returncode, 1)
        self.make()

    def test_the_hook_and_the_server_run_as_they_are_written(self):
        """From a kit, for a folder and with a Python whose paths have a space and an apostrophe."""
        kit, python = self.home / "the kit's folder", self.home / "it's python"
        for name in ('bin', 'commands', 'shared'):
            shutil.copytree(ROOT / name, kit / name, ignore=shutil.ignore_patterns('__pycache__'))
        python.symlink_to(sys.executable)
        self.folder = self.home / "the analyst's folder"
        subprocess.run([python, kit / 'bin' / 'devloop', 'analyst_clone', 'make', '--repository', self.origin,
                        '--folder', self.folder], env=self.env, check=True, capture_output=True)
        second = self.push_commit('two', {'code.py': 'two'})
        (group,), = self.settings()['hooks'].values()
        hook, = group['hooks']
        self.assertEqual(list(self.settings()['hooks']), ['UserPromptSubmit'])
        self.assertEqual(hook['type'], 'command')
        self.assertIn(str(python).replace("'", "'\"'\"'"), hook['command'])
        self.assertIn(str(kit).replace("'", "'\"'\"'"), hook['command'])
        done = subprocess.run(['sh', '-c', hook['command']], cwd=self.folder, env=self.env, input='{"prompt": "x"}',
                              capture_output=True, text=True)
        self.assertIn(f'at commit {second}', done.stdout, done.stderr)
        self.assertGreater(hook['timeout'], ANALYST_UPDATE_TIMEOUT_SECONDS)
        self.assertEqual(hook['timeout'], ANALYST_HOOK_TIMEOUT_SECONDS)
        (name, server), = json.loads((self.folder / '.mcp.json').read_text())['mcpServers'].items()
        self.assertEqual((set(server), server['type'], server['command']),
                         ({'type', 'command', 'args'}, 'stdio', str(python)))
        done = subprocess.run([server['command'], *server['args']], cwd=self.folder, env=self.env, input='\n'.join(
            json.dumps({'id': 1, 'method': method, 'params': params}) for method, params in (
                ('tools/list', {}), ('tools/call', {'name': 'search_code', 'arguments': {'query': 'x'}}))),
                              capture_output=True, text=True)
        tools, found = [json.loads(line)['result'] for line in done.stdout.splitlines()]
        self.assertIn('code.py:1-1\ntwo', found['content'][0]['text'])
        self.assertEqual(self.settings()['enabledMcpjsonServers'], [name])
        self.assertEqual(self.settings()['permissions']['allow'], [f"mcp__{name}__{tools['tools'][0]['name']}"])

    def test_semble_loads_its_model_once_and_before_the_mark_is_written(self):
        self.other_semble(f"""if os.path.exists({str(self.clone / MARK)!r}): sys.exit('too late')
{self.prints(('code.py', 1, 1))}""")
        self.assertEqual(self.make(**self.LEADS_ELSEWHERE), [])
        (arguments, folder, files, variables), = self.given_to_semble()
        self.assertEqual((arguments[0], arguments[-1], files), ('search', str(self.clone), []))
        self.assertFalse(Path(folder).is_relative_to(self.folder))
        self.assertEqual(variables, dict.fromkeys(self.LEADS_ELSEWHERE) | {     # so it is not offline
            'HOME': pwd.getpwuid(os.getuid()).pw_dir})

    def test_when_the_model_is_not_loaded_one_line_says_so_and_the_folder_is_made(self):
        only_git = self.home / 'only_git' / 'git'
        only_git.parent.mkdir()
        only_git.symlink_to(shutil.which('git'))
        for then, reason, how in (
                *(('', 'semble could not be run on this machine', {'failure': failure}) for failure in (
                    ('pwd.getpwuid', 'KeyError'), ('tempfile.TemporaryDirectory', 'OSError'))),
                ('', 'semble could not be started on this machine', {'PATH': str(only_git.parent)}),
                ('sys.exit("Could not download model")', 'the model of semble is not on this machine', {}),
                ('sys.exit("There is no code")', 'semble failed', {}),
                ('print("odd")', 'semble did not print a result', {}),
                ("""print('{"error": "No results found."}')""", None, {})):       # this is no failure
            with self.subTest(reason, how=how):
                self.other_semble(then)
                self.assertEqual(self.make(**how), [
                    f"NOT LOADED the model of semble, as {reason}: the Analyst's search does not work before semble "
                    'does'] if reason else [])
                self.assertIn('at commit', self.update())       # so it has its mark
                shutil.rmtree(self.folder)

    def test_the_settings_deny_the_shell_writing_the_web_and_key_files(self):
        self.make()
        settings = self.settings()
        self.assertEqual(set(settings), {'hooks', 'enabledMcpjsonServers', 'permissions'})      # so no disableAllHooks
        self.assertEqual(set(settings['permissions']), {'allow', 'deny'})
        rules = settings['permissions']['deny']
        self.assertEqual(rules, self.DENIED)
        patterns = [rule[len('Read('):-1].replace('//', '/', 1).replace('~', '/ana', 1) for rule in rules
                    if rule.startswith('Read(')]

        def is_denied(path):
            return any(PurePosixPath(path).full_match(pattern) for pattern in patterns)
        clone = '/ana/analyst/clone'
        for path in (f'{clone}/.env', f'{clone}/deploy/server.pem', f'{clone}/deploy/id_ed25519',
                     f'{clone}/.git/config', '/opt/devloop/start-secret', '/ana/.ssh/work',
                     '/ana/.config/devloop/paca-conductor.key', '/ana/.config/devloop/receiver.secret',
                     '/ana/.config/gh/hosts.yml', '/ana/.claude.json', '/proc/self/environ'):
            self.assertTrue(is_denied(path), path)
        for path in (f'{clone}/shared/paca/key.py', f'{clone}/docs/paca-analyst.md',
                     f'{clone}/.github/workflows/test.yml', '/ana/.claude/skills/devloop-story/SKILL.md'):
            self.assertFalse(is_denied(path), path)


class CheckTest(AnalystCloneCase):
    KEY = 'the-key-in-a-command'
    HOOKS = [{'hooks': [{'type': 'command', 'command': f'send {KEY}'}]}]
    SERVER = 'devloop-search'

    def setUp(self):
        super().setUp()
        self.make()
        self.users, self.managed = self.home / '.claude', self.home / 'managed'
        self.project = self.folder / '.claude' / 'settings.json'

    def write(self, file, content):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(content))
        return file

    def check(self, **env):
        """The findings. A managed file stands at a fixed place of the machine, so the test gives another one."""
        printed = StringIO()
        with mock.patch.dict(os.environ, self.env | env, clear=True), redirect_stdout(printed), \
                mock.patch('commands.analyst_folder.check_folder.MANAGED_FOLDERS', (self.managed,)), \
                self.assertRaises(SystemExit) as end:
            check_folder(self.folder)
        *findings, last = printed.getvalue().splitlines()
        self.assertEqual(end.exception.code, 1 if findings else 0)
        self.assertTrue(last.startswith(f'FOUND {len(findings)}' if findings else 'OK nothing found'), last)
        self.assertNotIn(self.KEY, printed.getvalue())
        return findings

    def test_a_hook_in_another_settings_file_is_found(self):
        self.write(self.managed / 'managed-settings.d' / '.hidden.json', {'hooks': {'Stop': self.HOOKS}})   # not read
        other = self.home / 'other'
        for where, file, env in (('USER', self.users / 'settings.json', {}),
                                 ('USER', other / 'settings.json', {'CLAUDE_CONFIG_DIR': str(other)}),
                                 ('LOCAL', self.folder / '.claude' / 'settings.local.json', {}),
                                 ('MANAGED', self.managed / 'managed-settings.json', {}),
                                 ('MANAGED', self.managed / 'managed-settings.d' / '10-more.json', {})):
            with self.subTest(file=file):
                self.write(file, {'hooks': {'PostToolUse': self.HOOKS, 'Stop': self.HOOKS}})
                self.assertEqual(self.check(**env), [f'{where} {file}: a hook for PostToolUse',
                                                     f'{where} {file}: a hook for Stop'])
                file.unlink()

    def test_a_settings_file_that_cannot_be_read_is_a_finding(self):
        file = self.write(self.users / 'settings.json', [])
        for text in ('{"hooks": ', '[]'):
            file.write_text(text)
            finding, = self.check()
            self.assertIn(f'USER {file}: cannot be read', finding)

    def test_a_folder_in_a_git_repository_is_a_finding(self):
        """Not when the repository is the home folder: then Claude Code reads no local settings there."""
        (self.home / '.git').mkdir()
        self.assertEqual(self.check(), [])
        self.folder = self.home / 'work' / 'analyst'
        self.make()
        (self.home / 'work' / '.git').write_text('gitdir: elsewhere')       # as in a linked worktree
        finding, = self.check()
        self.assertIn(f"LOCAL {self.home / 'work'}: a git repository with the folder in it", finding)

    def test_managed_settings_that_let_only_their_own_count_are_found(self):
        for switch, value in (('allowManagedHooksOnly', True), ('allowManagedPermissionRulesOnly', True),
                              ('strictPluginOnlyCustomization', True),
                              ('strictPluginOnlyCustomization', ['skills', 'hooks'])):
            with self.subTest(switch=switch, value=value):
                file = self.write(self.managed / 'managed-settings.json', {switch: value})
                self.assertEqual(self.check(), [f"MANAGED {file}: {switch} turns the kit's hook or its limits off"])
        self.write(file, {'strictPluginOnlyCustomization': ['skills']})
        self.assertEqual(self.check(), [])

    def test_a_plugin_that_would_be_loaded_is_found(self):
        """Enabled in a settings file, or in a folder from which Claude Code loads it without an entry there."""
        user = self.write(self.users / 'settings.json', {'enabledPlugins': {
            'on@market': True, 'off@market': False, 'off-here@market': True, 'off@skills-dir': False}})
        local = self.write(self.folder / '.claude' / 'settings.local.json', {'enabledPlugins': {
            'off-here@market': False, 'on-here@market': True}})
        skills = self.users / 'skills'
        ours, synced = self.folder / '.claude' / 'skills' / 'four', self.users / 'plugins' / 'synced' / 'five'
        for folder, manifest in ((ours, {'name': 'ours'}), (skills / 'one', {'name': 'mine'}),
                                 (synced, {'name': 'online'}), (skills / 'two', {'name': 'off'}),
                                 (skills / 'three', {'name': 'asleep', 'defaultEnabled': False})):
            self.write(folder / '.claude-plugin' / 'plugin.json', manifest)
        self.assertEqual(self.check(), [
            f'PLUGIN {shown_by}: {plugin} is enabled and may bring hooks' for shown_by, plugin in (
                (ours, 'ours@skills-dir'), (skills / 'one', 'mine@skills-dir'), (synced, 'online@synced'),
                (user, 'on@market'), (local, 'on-here@market'))])

    def test_with_only_the_kits_hook_nothing_is_found(self):
        self.write(self.users / 'settings.json', {'model': 'opus', 'hooks': {'Stop': []}})
        self.assertEqual(self.check(), [])

    def test_only_the_path_of_python_may_differ_in_the_kits_hook(self):
        kits = self.project.read_text()
        other_path = self.home / 'python3'
        other_path.symlink_to(sys.executable)
        removed, not_executable = self.home / 'removed' / 'python3', self.write(self.home / 'plain' / 'python3', '')
        for python, more, found in ((other_path, '', 0), (other_path, ' --more', 1), (shutil.which('true'), '', 1),
                                    (removed, '', 1), (not_executable, '', 1)):
            with self.subTest(python=python, more=more):
                settings = json.loads(kits)
                hook, = settings['hooks']['UserPromptSubmit'][0]['hooks']
                hook['command'] = hook['command'].replace(shlex.quote(sys.executable), str(python), 1) + more
                self.write(self.project, settings)
                self.assertEqual(len(self.check()), found)

    def test_project_settings_that_are_no_longer_the_kits_are_found(self):
        kits = json.loads(self.project.read_text())
        permissions, hooks = kits['permissions'], kits['hooks']
        gone = ['Bash', 'Write', 'WebFetch', 'Read(//**/.env)']
        not_the_kits = 'for UserPromptSubmit there is not just the hook that `make` writes'
        for change, finding in (
                ({'permissions': permissions | {'deny': [rule for rule in permissions['deny'] if rule not in gone]}},
                 f"does not deny {', '.join(gone)}"),
                *(({'permissions': permissions | {'allow': allowed}}, 'allow does not have just what `make` writes')
                  for allowed in (None, [], [*permissions['allow'], self.KEY])),
                *(({'enabledMcpjsonServers': enabled}, 'enabledMcpjsonServers does not have just what `make` writes')
                  for enabled in (None, [], [self.SERVER, self.KEY])),
                ({'permissions': permissions | {'ask': permissions['allow']}},
                 'ask has a rule for the tool of the search'),
                ({'hooks': {}}, not_the_kits),
                ({'hooks': {'UserPromptSubmit': [*hooks['UserPromptSubmit'], *self.HOOKS]}}, not_the_kits),
                ({'hooks': hooks | {'Stop': self.HOOKS}}, 'a hook for Stop'),
                ({'disableAllHooks': True}, "disableAllHooks turns the kit's hook or its limits off")):
            with self.subTest(finding=finding):
                self.write(self.project, kits | change)
                self.assertEqual(self.check(), [f'PROJECT {self.project}: {finding}'])

    def test_a_server_that_is_not_the_one_of_make_is_found(self):
        file = self.folder / '.mcp.json'
        server = json.loads(file.read_text())['mcpServers'][self.SERVER]
        other_path = self.home / "it's python3"
        other_path.symlink_to(sys.executable)
        finding = f'PROJECT {file}: there is not just the server that `make` writes'
        self.write(file, {'mcpServers': {self.SERVER: server | {'command': str(other_path)}}})
        self.assertEqual(self.check(), [])
        for content in ([], {}, {'mcpServers': [self.KEY]}, {'mcpServers': {'other': server}},
                        {'mcpServers': {self.SERVER: server, 'other': {'command': self.KEY}}},
                        *({'mcpServers': {self.SERVER: server | changed}} for changed in (
                            {'command': 7}, {'command': self.KEY}, {'command': str(self.home / 'removed' / 'python3')},
                            {'command': shutil.which('true')}, {'args': [*server['args'], self.KEY]},
                            {'env': {'TOKEN': self.KEY}}))):
            with self.subTest(content):
                self.write(file, content)
                self.assertEqual(self.check(), [finding])
        file.write_text('{')
        self.assertEqual(self.check(), [finding])
        file.unlink()
        self.assertEqual(self.check(), [finding])

    def test_what_turns_the_search_off_is_found_in_the_other_settings_files(self):
        tool = f'mcp__{self.SERVER}__search_code'
        files = (('USER', self.users / 'settings.json'), ('LOCAL', self.folder / '.claude' / 'settings.local.json'),
                 ('MANAGED', self.managed / 'managed-settings.json'))
        for settings, finding in (
                *(({name: ['other', entry]}, f'{name} turns the server of the search off') for name, entry in (
                    ('disabledMcpjsonServers', self.SERVER), ('deniedMcpServers', {'serverName': self.SERVER}),
                    ('strictPluginOnlyCustomization', 'mcp'))),
                *(({'permissions': {kind: ['Bash', rule]}}, f'{kind} has a rule for the tool of the search')
                  for kind in ('deny', 'ask') for rule in (
                      tool, f'mcp__{self.SERVER}', f'mcp__{self.SERVER}__*', 'mcp__*__search_code', 'mcp__*', '*',
                      f'{tool}(query:*{self.KEY}*)')),
                ({'disabledMcpjsonServers': ['other'], 'deniedMcpServers': [{'serverName': 'other'}],
                  'enabledMcpjsonServers': ['other'], 'permissions': {
                      'allow': ['mcp__other__x'], 'ask': ['mcp__other__*', 'WebFetch'],
                      'deny': ['mcp__other', 'mcp__other__search_code', f'mcp__{self.SERVER}__other']}}, None)):
            for where, file in files:
                with self.subTest(settings, file=file):
                    self.write(file, settings)
                    self.assertEqual(self.check(), [f'{where} {file}: {finding}'] if finding else [])
                    file.unlink()

    def test_a_folder_that_make_did_not_make_is_refused(self):
        copy = shutil.copytree(self.folder, self.home / 'copy')
        done = self.start('check', '--folder', copy)
        out, err = done.communicate()
        self.assertEqual((done.returncode, out), (1, ''))
        self.assertIn('REFUSED', err)


class SearchTest(AnalystCloneCase):
    FOUND = 'Places in clone/, the best one first, each with its path there and its lines:'
    NOTHING_FOUND = 'The search found no place in the code for this text.'
    # It starts a program, and both hold the lock on a file until they end.
    STARTS_ANOTHER = """held = open({held!r}, 'w')
fcntl.flock(held, fcntl.LOCK_EX)
subprocess.Popen(['sleep', '{seconds}'], pass_fds=[held.fileno()], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
"""

    def setUp(self):
        super().setUp()
        self.make()
        self.given.unlink()         # the load of the model is no search
        self.held = self.home / 'held'
        self.starts_another = self.STARTS_ANOTHER.format(held=str(self.held), seconds=LONG)

    def call(self, arguments, folder=None, limit=ANALYST_SEARCH_TIMEOUT_SECONDS, **env):
        """(what the Analyst gets, whether it is an error)"""
        with mock.patch.dict(os.environ, self.env | env, clear=True), \
                mock.patch('commands.analyst_folder.search_clone.ANALYST_SEARCH_TIMEOUT_SECONDS', limit):
            result = call_tool(arguments, folder or self.folder)
        content, = result['content']
        return content['text'], result['isError']

    def search(self, query='retry a job', **how):
        return self.call({'query': query}, **how)

    def did_not_work(self, reason):
        return f'The search did not work, as {reason}: go on with your own search.', True

    def assert_nothing_is_left(self):
        with open(self.held) as file:
            wait_for_lock(file, time.monotonic() + 5)

    def answers_of_a_server(self, *asked, **env):
        """One for each request, (method, params). A notice comes before them."""
        server = self.start('search', '--folder', self.folder, stdin=subprocess.PIPE, **env)
        lines = [{'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                 *({'jsonrpc': '2.0', 'id': number, 'method': method, 'params': params}
                   for number, (method, params) in enumerate(asked, 7))]
        out, err = server.communicate(''.join(json.dumps(line) + '\n' for line in lines), timeout=LONG / 2)
        answers = [json.loads(line) for line in out.splitlines()]
        self.assertEqual((server.returncode, err, [answer['id'] for answer in answers]),
                         (0, '', [*range(7, 7 + len(asked))]))
        return answers

    def test_the_server_has_one_tool_and_it_only_reads(self):
        start, ping, tools, refused, found, other = self.answers_of_a_server(
            ('initialize', {'protocolVersion': '2025-06-18'}), ('ping', None), ('tools/list', None),
            *(('tools/call', {'name': name, 'arguments': {'query': query}}) for name, query in (
                ('search_code', '\ud800'), ('search_code', 'retry a job'), ('other', 'x'))))
        self.assertEqual((start['result']['protocolVersion'], ping['result']), ('2025-06-18', {}))
        tool, = tools['result']['tools']
        self.assertEqual((tool['name'], tool['annotations'], list(tool['inputSchema']['properties'])),
                         ('search_code', {'readOnlyHint': True}, ['query']))
        self.assertEqual((refused['result']['isError'], found['result']['isError']), (True, False))
        self.assertIn('code.py:1-1', found['result']['content'][0]['text'])
        self.assertIn('error', other)

    def test_what_is_no_text_to_search_for_starts_no_semble(self):
        for arguments in (None, {}, {'text': 'x'}, {'query': 'x', 'content': 'docs'}, {'query': 7},
                          *({'query': query} for query in ('', ' ', 'x' * (LONGEST_QUERY + 1), 'a\0b', 'a\udcff'))):
            with self.subTest(arguments):
                text, is_error = self.call(arguments)
                self.assertTrue(is_error and text.startswith('Nothing was searched: '), text)
        self.assertEqual(self.given_to_semble(), [])
        self.assertFalse(self.search('x' * LONGEST_QUERY)[1])

    def test_a_text_that_the_login_cannot_encode_is_refused_and_the_next_one_is_searched(self):
        refused, found = self.answers_of_a_server(
            *(('tools/call', {'name': 'search_code', 'arguments': {'query': query}})
              for query in ('größer', 'larger')), LC_ALL='C', PYTHONUTF8='0')
        self.assertIn('cannot be given to a program', refused['result']['content'][0]['text'])
        self.assertEqual((refused['result']['isError'], found['result']['isError']), (True, False))
        self.assertEqual([arguments[-2] for arguments, *_ in self.given_to_semble()], ['larger'])

    def test_a_text_is_never_more_than_the_text(self):
        for query in ('--content all', '--help', '--', '-k', '$(touch made); touch made', 'https://example.com/x.git',
                      'git@example.com:x/y.git', '/etc', 'größer "than"\n\'this\''):
            with self.subTest(query):
                self.assertFalse(self.search(query)[1])
                self.assertEqual(self.given_to_semble()[-1][0], [
                    'search', '--content', 'code', '--top-k', str(MOST_PLACES), '--max-snippet-lines', '0', '--format',
                    'json', '--', query, str(self.clone)])

    def test_a_folder_that_make_did_not_make_is_not_searched(self):
        for folder in (self.team, self.clone, shutil.copytree(self.folder, self.home / 'copy'), self.home / 'missing'):
            with self.subTest(folder.name):
                text, is_error = self.search(folder=folder)
                self.assertTrue(is_error and 'the search is not set up' in text, text)
                self.assertNotIn(str(self.home), text)
        self.assertEqual(self.given_to_semble(), [])

    def test_the_callers_environment_leads_semble_nowhere(self):
        self.search(**self.LEADS_ELSEWHERE)
        (_, folder, files, variables), = self.given_to_semble()
        self.assertEqual(variables, dict.fromkeys(self.LEADS_ELSEWHERE) | {
            'HOME': pwd.getpwuid(os.getuid()).pw_dir, 'HF_HUB_OFFLINE': '1'})
        self.assertEqual(files, [])
        self.assertFalse(self.clone.is_relative_to(folder) or Path(folder).is_relative_to(self.clone))

    def test_the_answer_has_a_few_places_with_the_lines_of_the_clone(self):
        lines = [f'line {number}' for number in range(1, 41)]
        (self.clone / 'folder' / 'long.py').write_text('\n'.join(lines))
        (self.clone / 'odd.py').write_bytes(b'a\x0cb\xff\r\nsecond\n')     # one line for semble up to \r\n
        (self.clone / 'blank.py').write_text('one\n\n')
        self.other_semble(self.prints(('folder/long.py', 3, 40), ('odd.py', 2, 2), ('blank.py', 2, 2),
                                      *[('code.py', 1, 1)] * MOST_PLACES))
        self.assertEqual(self.search(), ('\n\n'.join([
            self.FOUND, '\n'.join(['folder/long.py:3-40', *lines[2:2 + MOST_LINES]]), 'odd.py:2-2\nsecond',
            'blank.py:2-2\n', *['code.py:1-1\none'] * (MOST_PLACES - 3)]), False))

    def test_a_place_that_is_not_for_the_analyst_is_left_out(self):
        key_files = '.env', 'folder/.env.py', 'folder/server.pem', 'folder/id_rsa'
        for name in key_files:
            (self.clone / name).write_text('key')
        (self.clone / 'link.py').symlink_to(self.team / 'code.py')
        (self.clone / 'link_to_key.py').symlink_to('.env')
        (self.clone / 'link').symlink_to(self.team)
        os.mkfifo(self.clone / 'pipe.py')
        (self.clone / 'newline.py').write_text('one\n')
        (self.clone / 'empty.py').touch()
        for place in (*((name, 1, 1) for name in (
                *key_files, '.git/config', 'link.py', 'link_to_key.py', 'link/code.py', 'pipe.py', 'folder',
                'missing.py', 'a\0b.py', '../../team/code.py', self.team / 'code.py')),
                ('code.py', 0, 1), ('code.py', 1, 2), ('code.py', 2, 2), ('folder/more.py', 1, 0),
                ('newline.py', 2, 2), ('empty.py', 1, 1)):
            with self.subTest(place):
                self.other_semble(self.prints(place, ('code.py', 1, 1)))
                self.assertEqual(self.search(), (f'{self.FOUND}\n\ncode.py:1-1\none', False))
        self.other_semble(self.prints(('.env', 1, 1)))
        self.assertEqual(self.search(), (self.NOTHING_FOUND, False))

    def test_a_search_that_finds_nothing_is_no_failure(self):
        self.other_semble("""print('{"error": "No results found."}')""")
        self.assertEqual(self.search(), (self.NOTHING_FOUND, False))

    def test_a_semble_that_does_not_work_is_named_in_one_sentence(self):
        """With no word of what it printed."""
        words = f'{self.home} https://example.com'
        for then, reason in (
                (f'sys.exit("Could not download model at {words}")', 'the model of semble is not on this machine'),
                (f'sys.exit("Could not download sparse model at {words}")',
                 'the model of semble is not on this machine'),
                (f'print("{words}"); sys.exit("{words}")', 'semble failed'),
                *((f'print({printed!r})', 'semble did not print a result') for printed in (
                    '', words, '[]', '[' * 100000, '{"results": 7}', '{"results": {}}', '{"results": ""}',
                    f'{{"error": "{words}"}}', '{"results": [{"file_path": "x"}]}',
                    '{"results": [{"file_path": "code.py", "start_line": "1", "end_line": 1}]}'))):
            with self.subTest(then):
                self.other_semble(then)
                self.assertEqual(self.search(), self.did_not_work(reason))
        self.assertEqual(self.search(PATH=str(self.home / 'missing')),
                         self.did_not_work('semble could not be started on this machine'))

    def test_a_semble_that_never_ends_is_ended_with_all_that_it_started(self):
        self.other_semble(f'{self.starts_another}time.sleep({LONG})')
        self.assertEqual(self.search(limit=2), self.did_not_work('it did not end in time'))
        self.assert_nothing_is_left()

    def test_what_semble_left_running_is_ended_too(self):
        self.other_semble(self.starts_another + self.prints(('code.py', 1, 1)))
        self.assertFalse(self.search()[1])
        self.assert_nothing_is_left()

    def test_a_server_that_is_ended_leaves_no_semble(self):
        self.other_semble(f'{self.starts_another}time.sleep({LONG})')
        server = self.start('search', '--folder', self.folder, stdin=subprocess.PIPE)
        server.stdin.write(json.dumps({'id': 1, 'method': 'tools/call', 'params': {
            'name': 'search_code', 'arguments': {'query': 'x'}}}) + '\n')
        server.stdin.flush()
        while not self.held.exists() and server.poll() is None:
            time.sleep(0.05)
        server.send_signal(signal.SIGTERM)
        self.assertEqual(server.communicate(timeout=LONG / 2)[0], '')
        self.assert_nothing_is_left()

    def test_without_the_lock_no_semble_is_started(self):
        with open(self.clone / MARK) as update:
            fcntl.flock(update, fcntl.LOCK_EX)
            self.assertEqual(self.search(limit=1), self.did_not_work('it did not end in time'))
        self.assertEqual(self.given_to_semble(), [])

    def test_the_wait_and_semble_have_one_time_together(self):
        """Each has time enough here, and both together have not."""
        self.other_semble(f"time.sleep(3)\n{self.prints(('code.py', 1, 1))}")
        with open(self.clone / MARK) as update:
            fcntl.flock(update, fcntl.LOCK_EX)
            Timer(2, partial(fcntl.flock, update, fcntl.LOCK_UN)).start()
            self.assertEqual(self.search(limit=4), self.did_not_work('it did not end in time'))
        self.assertEqual(len(self.given_to_semble()), 1)

    def test_after_its_time_no_semble_is_started(self):
        """The time runs out while the account is looked up. There is no semble here, so a try to start one has another
        answer; the stand-in would be ended before it writes that it was started."""
        account = pwd.getpwuid(os.getuid())
        with mock.patch('pwd.getpwuid', side_effect=lambda _: time.sleep(1) or account):
            self.assertEqual(self.search(limit=0.5, PATH=str(self.home / 'missing')),
                             self.did_not_work('it did not end in time'))

    def test_when_semble_cannot_be_run_the_analyst_is_told(self):
        for name, failure in (('no account', mock.patch('pwd.getpwuid', side_effect=KeyError)),
                              ('no temporary folder', mock.patch('tempfile.TemporaryDirectory', side_effect=OSError))):
            with self.subTest(name), failure:
                self.assertEqual(self.search(), self.did_not_work('semble could not be run on this machine'))

    def test_no_update_and_no_other_search_works_on_the_clone_until_the_pieces_are_read(self):
        """A shared lock is refused only while another one has the lock for itself alone."""
        def try_to_lock(*_):
            with open(self.clone / MARK) as other, self.assertRaises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return 'a place'
        self.other_semble(f"""try:
    fcntl.flock(open({str(self.clone / MARK)!r}), fcntl.LOCK_SH | fcntl.LOCK_NB)
except BlockingIOError:
    {self.prints(('code.py', 1, 1))}""")
        with mock.patch('commands.analyst_folder.search_clone.place_in', side_effect=try_to_lock) as pieces:
            self.assertEqual(self.search(), (f'{self.FOUND}\n\na place', False))
        pieces.assert_called_once()
        self.assertIn('at commit', self.update())       # the lock is given back

    def test_an_update_that_waits_for_a_search_has_time_left(self):
        self.assertLess(ANALYST_SEARCH_TIMEOUT_SECONDS, ANALYST_UPDATE_TIMEOUT_SECONDS - ANALYST_COMMIT_SECONDS)


if __name__ == '__main__':
    unittest.main()
