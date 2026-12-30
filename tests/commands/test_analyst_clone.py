"""`devloop analyst_clone`: the folder that it makes for the Analyst, and the update of the clone in it. The origin is a
repository in a temporary folder, and Claude Code is not asked: its hook is run here as the settings have it, and its
files for the check are written here into a temporary home folder."""
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout, suppress
from io import StringIO
from pathlib import Path, PurePosixPath
from unittest import mock

from commands.analyst_folder.check_folder import check_folder
from commands.analyst_folder.clone_mark import MARK
from commands.analyst_folder.update_clone import HEAD_LOCK
from shared.connections import ANALYST_HOOK_TIMEOUT_SECONDS, ANALYST_UPDATE_TIMEOUT_SECONDS
from shared.kit_folder import KIT_FOLDER as ROOT

LAUNCHER = ROOT / 'bin' / 'devloop'
# The same command with other limits: the seconds for all of it, and those of them that are kept to read the commit.
WITH_LIMITS = '''import sys
from commands.analyst_folder import update_clone
update_clone.ANALYST_UPDATE_TIMEOUT_SECONDS, update_clone.ANALYST_COMMIT_SECONDS = {}, {}
from commands.analyst_clone import main
main()
'''
# A git that first does what the test says, for the one command that it names or for `any`.
OTHER_GIT = '''#!/bin/sh
for word; do case $word in {command}) {first} ;; esac; done
exec '{git}' "$@"
'''
LONG = 60       # seconds that a slow git takes: no test may last so long


class AnalystCloneCase(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.home)
        self.env = {'HOME': str(self.home), 'PATH': os.environ['PATH'], 'GIT_CONFIG_NOSYSTEM': '1',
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

    def start(self, *args, limits=None, stdout=subprocess.PIPE, **env):
        program = ['-c', WITH_LIMITS.format(*limits)] if limits else [LAUNCHER, 'analyst_clone']
        return subprocess.Popen([sys.executable, *program, *map(str, args)], cwd=ROOT, env=self.env | env, text=True,
                                stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.PIPE)

    def make(self):
        done = self.start('make', '--repository', self.origin, '--folder', self.folder)
        out, err = done.communicate()
        self.assertEqual((done.returncode, out), (0, f'MADE {self.folder}\n'), err)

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
    def settings(self):
        return json.loads((self.folder / '.claude' / 'settings.json').read_text())

    def test_it_refuses_a_folder_with_something_in_it(self):
        self.folder.mkdir()
        (self.folder / 'notes').write_text('mine')
        done = self.start('make', '--repository', self.origin, '--folder', self.folder)
        self.assertIn('REFUSED', done.communicate()[1])
        self.assertEqual((done.returncode, [path.name for path in self.folder.iterdir()]), (1, ['notes']))

    def test_after_a_clone_that_failed_it_can_be_tried_again(self):
        done = self.start('make', '--repository', self.home / 'missing', '--folder', self.folder)
        self.assertIn('FAILED git clone', done.communicate()[1])
        self.assertEqual(done.returncode, 1)
        self.make()

    def test_the_hook_runs_as_it_is_written(self):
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

    def test_the_settings_deny_the_shell_writing_the_web_and_key_files(self):
        self.make()
        settings = self.settings()
        self.assertEqual(set(settings), {'hooks', 'permissions'})       # so no disableAllHooks
        self.assertEqual(set(settings['permissions']), {'deny'})
        rules = settings['permissions']['deny']
        self.assertLessEqual({'Bash', 'PowerShell', 'Monitor', 'Edit', 'Write', 'NotebookEdit', 'EnterWorktree',
                              'WebFetch', 'WebSearch'}, set(rules))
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

    def test_a_hook_in_the_settings_of_the_user_is_found(self):
        for folder, env in ((self.users, {}), (self.home / 'other', {'CLAUDE_CONFIG_DIR': str(self.home / 'other')})):
            file = self.write(folder / 'settings.json', {'hooks': {'PostToolUse': self.HOOKS, 'Stop': self.HOOKS}})
            self.assertEqual(self.check(**env), [f'USER {file}: a hook for {event}'
                                                 for event in ('PostToolUse', 'Stop')])

    def test_a_settings_file_that_cannot_be_read_is_a_finding(self):
        file = self.write(self.users / 'settings.json', [])
        for text in ('{"hooks": ', '[]'):
            file.write_text(text)
            finding, = self.check()
            self.assertIn(f'USER {file}: cannot be read', finding)

    def test_a_hook_in_the_local_settings_is_found(self):
        """In the folder, and at the root of a repository that it is in, but not when that root is the home folder."""
        work = self.home / 'work'
        self.folder = work / 'analyst'
        self.make()
        findings = [f"LOCAL {self.write(place / '.claude' / 'settings.local.json', {'hooks': {'Stop': self.HOOKS}})}: "
                    'a hook for Stop' for place in (self.folder, work, self.home)]
        for root, found in ((self.home, findings[:1]), (work, findings[:2])):
            (root / '.git').mkdir()
            self.assertEqual(self.check(), found)

    def test_a_hook_in_managed_settings_is_found(self):
        files = [self.write(self.managed / name, {'hooks': {'Stop': self.HOOKS}})
                 for name in ('managed-settings.json', 'managed-settings.d/10-more.json')]
        self.write(self.managed / 'managed-settings.d' / '.hidden.json', {'hooks': {'Stop': self.HOOKS}})
        self.assertEqual(self.check(), [f'MANAGED {file}: a hook for Stop' for file in files])

    def test_managed_settings_that_let_only_their_own_count_are_found(self):
        switches = ('allowManagedHooksOnly', 'allowManagedPermissionRulesOnly')
        file = self.write(self.managed / 'managed-settings.json', dict.fromkeys(switches, True))
        self.assertEqual(self.check(), [f"MANAGED {file}: {switch} turns the kit's hook or its limits off"
                                        for switch in switches])

    def plugin(self, folder, name, *events, **more):
        self.write(folder / '.claude-plugin' / 'plugin.json', {'name': name, **more})
        return self.write(folder / 'hooks' / 'hooks.json', {'hooks': {event: self.HOOKS for event in events}})

    def test_a_hook_of_an_enabled_plugin_from_a_marketplace_is_found(self):
        records, own = self.users / 'plugins', self.home / 'own'
        names = ('copied', 'off', 'off-here')
        market = records / 'marketplaces' / 'far'
        self.write(self.users / 'settings.json', {'enabledPlugins': {
            'copied@far': True, 'off@far': False, 'off-here@far': True, 'missing@far': True, 'in-place@near': True}})
        self.write(self.folder / '.claude' / 'settings.local.json', {'enabledPlugins': {'off-here@far': False}})
        for file, name, source, place in (('known_marketplaces.json', 'near', 'directory', own),
                                          ('known_marketplaces_claudeai.json', 'far', 'other', market)):
            self.write(records / file, {name: {'source': {'source': source}, 'installLocation': str(place)}})
        self.write(records / 'installed_plugins.json', {'plugins': {
            f'{name}@{origin}': [{'installPath': str(records / 'cache' / name)}]
            for name, origin in (*((name, 'far') for name in names), ('in-place', 'near'))}})
        far = self.write(market / '.claude-plugin' / 'marketplace.json', {'plugins': [
            {'name': name, 'source': f'./{name}', 'hooks': {'Stop': self.HOOKS}} for name in names]})
        self.write(own / '.claude-plugin' / 'marketplace.json', {'plugins': [{'name': 'in-place', 'source': './it'}]})
        for name in (*names, 'in-place'):
            self.plugin(records / 'cache' / name, name, 'PostToolUse',
                        hooks=['./more.json', {'SessionStart': self.HOOKS}])
        copied = records / 'cache' / 'copied'
        more = self.write(copied / 'more.json', {'hooks': {'SessionEnd': self.HOOKS}})
        self.plugin(market / 'copied', 'copied', 'PreCompact')      # its copy runs, and not this one
        near = self.write(self.plugin(own / 'it', 'in-place'), {'modules': ['./it.js']})
        self.assertEqual(self.check(), [
            f'PLUGIN {far}: a hook for Stop of copied@far',
            f"PLUGIN {copied / '.claude-plugin' / 'plugin.json'}: a hook for SessionStart of copied@far",
            f"PLUGIN {copied / 'hooks' / 'hooks.json'}: a hook for PostToolUse of copied@far",
            f'PLUGIN {more}: a hook for SessionEnd of copied@far',
            'PLUGIN missing@far is enabled, but its files were not found: its hooks are not known',
            f'PLUGIN {near}: a module with hooks of in-place@near'])

    def test_a_hook_of_an_enabled_plugin_from_no_marketplace_is_found(self):
        self.write(self.users / 'settings.json', {'enabledPlugins': {'off@skills-dir': False}})
        found = [f'PLUGIN {self.plugin(folder / name, name, 'Stop')}: a hook for Stop of {name}@{origin}'
                 for folder, name, origin in ((self.users / 'skills', 'mine', 'skills-dir'),
                                              (self.folder / '.claude' / 'skills', 'ours', 'skills-dir'),
                                              (self.users / 'plugins' / 'synced', 'online', 'synced'))]
        self.plugin(self.users / 'skills' / 'off', 'off', 'Stop')
        self.plugin(self.users / 'skills' / 'asleep', 'asleep', 'Stop', defaultEnabled=False)
        self.assertEqual(self.check(), found)

    def test_with_only_the_kits_hook_nothing_is_found(self):
        self.write(self.users / 'settings.json', {'model': 'opus', 'hooks': {'Stop': []}})
        self.assertEqual(self.check(), [])

    def test_project_settings_that_are_no_longer_the_kits_are_found(self):
        kits = json.loads(self.project.read_text())
        denied, hooks = kits['permissions']['deny'], kits['hooks']
        gone = ['Bash', 'Write', 'WebFetch', 'Read(//**/.env)']
        not_the_kits = 'for UserPromptSubmit there is not just the hook that `make` writes'
        for change, finding in (
                ({'permissions': {'deny': [rule for rule in denied if rule not in gone]}},
                 f"does not deny {', '.join(gone)}"),
                ({'hooks': {}}, not_the_kits),
                ({'hooks': {'UserPromptSubmit': [*hooks['UserPromptSubmit'], *self.HOOKS]}}, not_the_kits),
                ({'hooks': hooks | {'Stop': self.HOOKS}}, 'a hook for Stop'),
                ({'disableAllHooks': True}, "disableAllHooks turns the kit's hook or its limits off")):
            with self.subTest(finding=finding):
                self.write(self.project, kits | change)
                self.assertEqual(self.check(), [f'PROJECT {self.project}: {finding}'])

    def test_a_folder_that_make_did_not_make_is_refused(self):
        copy = shutil.copytree(self.folder, self.home / 'copy')
        done = self.start('check', '--folder', copy)
        out, err = done.communicate()
        self.assertEqual((done.returncode, out), (1, ''))
        self.assertIn('REFUSED', err)


if __name__ == '__main__':
    unittest.main()
