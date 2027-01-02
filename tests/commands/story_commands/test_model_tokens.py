"""The model tokens of a session are counted as the reference script counts them. The script is not in this repository:
the sums here are what it gave for exactly these sample files, whose ids and numbers are made up. Only the input of
Codex differs from it: the script left in it what was written to the cache."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from commands.story_commands.model_tokens import ModelTokens, count_model_tokens
from commands.story_commands.model_tokens_by_role import model_tokens_by_role
from shared.story.records import not_recorded
from tests.helpers.conversations import CONTENT, claude_code_entry, write_lines

START, END = '2026-01-02T03:10:00.000Z', '2026-01-02T03:20:00.000Z'


def codex_entry(time, model_tokens=None):
    fields = ('input_tokens', 'cached_input_tokens', 'cache_write_input_tokens', 'output_tokens')
    info = model_tokens and {'last_token_usage': dict(zip(fields, model_tokens)),
                             'total_token_usage': {'input_tokens': 999999}}
    return {'type': 'event_msg', 'timestamp': f'2026-01-02T03:{time}Z',
            'payload': {'type': 'token_count', 'info': info}}


def turn_context(model):
    return {'type': 'turn_context', 'timestamp': START, 'payload': {'model': model}}


def write_sample_files(claude_code_folder, codex_folder):
    folder = Path(claude_code_folder, '-work-clone')
    twice = claude_code_entry('12:00.000', 'm2', 'claude-a', (10, 700, 3000, 41), 200)
    write_lines(folder / 's1.jsonl', {'type': 'mode'},
                claude_code_entry('09:59.999', 'm1', 'claude-a', (100000, 0, 0, 1)),
                claude_code_entry('10:00.001', 'm1', 'claude-a', (100000, 0, 0, 1)),        # it began before the start
                claude_code_entry('10:00.000', 'm3', 'claude-b', (7, 50, 60, 8), 50), twice, twice,
                claude_code_entry('19:59.999', 'm4', 'claude-a', (3, 20, 500, 6), 0),
                claude_code_entry('19:00.000', 'm8', 'claude-a', (40000, 0, 0, 9)),
                claude_code_entry('20:00.000', 'm5', 'claude-a', (2000, 0, 0, 2)))
    write_lines(folder / 's1' / 'subagents' / 'agent-1.jsonl',
                claude_code_entry('13:00.000', 'm6', 'claude-a', (900, 80, 0, 17)),
                claude_code_entry('20:00.000', 'm8', 'claude-a', (40000, 0, 0, 9)))     # this file counts first
    write_lines(folder / 's2.jsonl', claude_code_entry('13:00.000', 'm7', 'claude-c', (1, 2, 3, 4)))
    day = Path(codex_folder, '2026', '01', '02')
    write_lines(day / 'rollout-x-s3.jsonl', {'type': 'session_meta', 'timestamp': START, 'payload': {'id': 's3'}},
                {'type': 'response_item', 'timestamp': START, 'payload': {'type': 'message', 'content': CONTENT}},
                codex_entry('10:00.000', (30, 10, 0, 2)), turn_context('gpt-a'), codex_entry('11:00.000'),
                codex_entry('09:59.999', (100000, 0, 0, 1)), codex_entry('12:00.000', (5000, 4200, 90, 33)),
                codex_entry('13:00.000', (6000, 5100, 0, 44)), turn_context('gpt-b'),
                codex_entry('14:00.000', (800, 0, 0, 5)), codex_entry('20:00.000', (2000, 1500, 0, 3)))
    write_lines(day / 'rollout-x-s4.jsonl', turn_context('gpt-c'), codex_entry('12:00.000', (9, 5, 0, 1)))
    for path in (folder / 's1.jsonl', day / 'rollout-x-s3.jsonl'):
        with path.open('a') as fh:
            fh.write(f'{{"type": "assistant", "content": "{CONTENT}')        # cut off


class ModelTokensTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folders = {name: str(Path(folder.name, name)) for name in ('claude_code', 'codex')}
        write_sample_files(*self.folders.values())

    def count(self, provider, session_id, end=END):
        session = {'role': 'developer', 'provider': provider, 'session_id': session_id, 'start': START, 'end': end}
        return count_model_tokens({'conversation_folders': self.folders}, session)

    def test_claude_code_counts_each_message_once_and_those_of_the_subagents(self):
        self.assertEqual(self.count('claude_code', 's1'), {'claude-a': ModelTokens(913, 600, 200, 3500, 64),
                                                           'claude-b': ModelTokens(7, 0, 50, 60, 8)})
        self.assertEqual(self.count('claude_code', 's2'), {'claude-c': ModelTokens(1, 2, 0, 3, 4)})

    def test_codex_counts_the_last_usage_of_each_token_count_without_the_cache_in_the_input(self):
        self.assertEqual(self.count('codex', 's3'), {'unknown': ModelTokens(20, 0, 0, 10, 2),
                                                     'gpt-a': ModelTokens(1610, 90, 0, 9300, 77),
                                                     'gpt-b': ModelTokens(800, 0, 0, 0, 5)})
        self.assertEqual(self.count('codex', 's4'), {'gpt-c': ModelTokens(4, 0, 0, 5, 1)})

    def test_without_an_end_all_from_the_start_on_counts(self):
        self.assertEqual(self.count('claude_code', 's1', end=None)['claude-a'],
                         ModelTokens(42913, 600, 200, 3500, 75))
        self.assertEqual(self.count('codex', 's3', end=None)['gpt-b'], ModelTokens(1300, 0, 0, 1500, 8))

    def test_a_session_without_its_conversation_file_is_not_measured(self):
        Path(self.folders['claude_code'], '-work-clone', 's1.jsonl').unlink()    # its subagent's stays
        for provider, session_id in (('claude_code', 's1'), ('codex', 's5')):
            self.assertEqual(self.count(provider, session_id), not_recorded('the session has no conversation file'))

    def test_a_folder_of_subagents_that_cannot_be_read_makes_the_role_not_measured(self):
        folder = Path(self.folders['claude_code'], '-work-clone', 's1', 'subagents')
        session = {'role': 'x', 'provider': 'claude_code', 'session_id': 's1', 'start': START, 'end': END}
        folder.chmod(0o300)
        self.addCleanup(folder.chmod, 0o700)
        self.assertEqual(model_tokens_by_role({'conversation_folders': self.folders}, {'sessions': [session]}), {
            'x': not_recorded('a conversation file could not be read: PermissionError')})

    def test_a_session_that_was_not_found_keeps_the_reason(self):
        self.assertEqual(self.count('codex', not_recorded('no conversation file fits')),
                         not_recorded('no conversation file fits'))

    def test_no_content_of_a_session_is_returned_or_printed(self):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
            counted = [self.count('claude_code', 's1'), self.count('codex', 's3')]
        self.assertNotIn(CONTENT, f'{counted}{printed.getvalue()}')


if __name__ == '__main__':
    unittest.main()
