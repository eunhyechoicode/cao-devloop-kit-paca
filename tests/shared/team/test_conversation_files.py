"""Which sessions of Claude Code and Codex began in a folder, from files of the form that the two programs write."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from shared.team.conversation_files import Conversation, files_of_session, read_conversations
from tests.helpers.conversations import write_claude_code_file, write_codex_file, write_lines


def at(second, millisecond):
    return datetime(2026, 1, 2, 3, 4, second, millisecond * 1000, timezone.utc)


class ConversationFilesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.cfg = {'conversation_folders': {name: str(self.folder / name) for name in ('claude_code', 'codex')}}
        self.workdir = self.folder / 'my clone' / 'a'

    def read(self, provider, workdir=None):
        return read_conversations(self.cfg, provider, str(workdir or self.workdir))

    def test_claude_code_has_a_file_for_each_session_in_a_folder_with_the_name_of_the_working_folder(self):
        write_claude_code_file(self.cfg, 's1', self.workdir, '2026-01-02T03:04:05.250Z', '2026-01-02T03:04:07.750Z')
        write_claude_code_file(self.cfg, 's2', self.folder / 'my-clone-a', '2026-01-02T03:04:09.000Z')  # the same name
        [file] = Path(self.cfg['conversation_folders']['claude_code']).glob('*/s1.jsonl')
        write_lines(file.parent / 's1' / 'subagents' / 'agent-1.jsonl',
                    {'timestamp': '2026-01-02T03:04:08.000Z', 'cwd': str(self.workdir)})
        with file.open('a') as fh:
            fh.write('{"type": "last"}\n{"timestamp": "2026-01-')       # one without a time, and one half written
        self.assertEqual(self.read('claude_code'), [Conversation('s1', at(5, 250), at(7, 750))])

    def test_claude_code_a_session_counts_for_the_folder_in_which_it_began(self):
        entries = [{'timestamp': '2026-01-02T03:04:05.250Z', 'cwd': str(folder)}
                   for folder in (self.workdir, self.workdir / 'docs')]
        name = str(self.workdir).replace('/', '-').replace(' ', '-')
        write_lines(self.folder / 'claude_code' / name / 's1.jsonl', *entries)
        self.assertEqual([found.session_id for found in self.read('claude_code')], ['s1'])

    def test_codex_says_in_the_first_line_where_and_when_the_session_began(self):
        write_codex_file(self.cfg, 's1', self.workdir, '2026-01-02T03:04:05.250Z', '2026-01-02T03:04:06.000Z',
                         '2026-01-02T03:04:07.750Z')
        write_codex_file(self.cfg, 's2', self.folder, '2026-01-02T03:04:05.250Z', '2026-01-02T03:04:06.000Z')
        write_lines(self.folder / 'codex' / '2025' / '01' / '02' / 'rollout-old.jsonl', {'id': 's3'})  # an older Codex
        self.assertEqual(self.read('codex'), [Conversation('s1', at(5, 250), at(7, 750))])

    def test_a_link_to_the_working_folder_is_that_folder(self):
        self.workdir.mkdir(parents=True)
        link = self.folder / 'link'
        link.symlink_to(self.workdir)
        write_claude_code_file(self.cfg, 's1', self.workdir, '2026-01-02T03:04:05.250Z')
        self.assertEqual([found.session_id for found in self.read('claude_code', link)], ['s1'])

    def test_without_a_file_there_is_no_session(self):
        self.assertEqual((self.read('claude_code'), self.read('codex')), ([], []))

    def test_a_folder_that_is_there_and_cannot_be_listed_is_an_error(self):
        write_claude_code_file(self.cfg, 's1', self.workdir, '2026-01-02T03:04:05.250Z')
        write_codex_file(self.cfg, 's2', self.workdir, '2026-01-02T03:04:05.250Z', '2026-01-02T03:04:06.000Z')
        for provider in ('claude_code', 'codex'):
            [file] = (self.folder / provider).glob('**/*.jsonl')
            for folder in file.parents[:len(file.relative_to(self.folder).parts) - 1]:
                with self.subTest(folder=folder.relative_to(self.folder)):
                    folder.chmod(0o300)         # what is in it can be opened by its name
                    self.addCleanup(folder.chmod, 0o700)
                    self.assertRaises(PermissionError, self.read, provider)
                    folder.chmod(0o700)
                    self.assertEqual(len(self.read(provider)), 1)

    def test_a_folder_of_subagents_that_cannot_be_listed_is_an_error(self):
        folder = self.folder / 'claude_code' / '-a'
        files = [folder / 's1' / 'agent-1.jsonl', folder / 's1' / 'subagents' / 'deeper' / 'agent-2.jsonl',
                 folder / 's1.jsonl']
        for file in files:
            write_lines(file, {})
        for unreadable in (folder / 's1', *files[1].parents[:2]):
            with self.subTest(folder=unreadable.relative_to(folder)):
                unreadable.chmod(0o300)
                self.addCleanup(unreadable.chmod, 0o700)
                self.assertRaises(PermissionError, files_of_session, self.cfg, 'claude_code', 's1')
                unreadable.chmod(0o700)
                self.assertEqual(files_of_session(self.cfg, 'claude_code', 's1'), list(map(str, files)))


if __name__ == '__main__':
    unittest.main()
