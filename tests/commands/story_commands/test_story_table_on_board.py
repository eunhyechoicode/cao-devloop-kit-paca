"""What a merged Story took, as one comment on the board when the Story is closed."""
import itertools
import json
import unittest
from pathlib import Path
from unittest import mock

from commands.story_commands.finish import do_close  # noqa: F401 - its show_pull_request is patched here
from commands.story_commands.tool_calls import add_up_calls
from shared.paca.api import Paca
from shared.story.records import write_record
from shared.team.roles import TeamRole
from tests.helpers.conversations import write_claude_code_file, write_codex_file
from tests.helpers.paca import DANA
from tests.helpers.story import S, StoryCase, sha


class StoryTableOnBoardTest(StoryCase):
    def close(self, code=0):
        return self.st('close', '--result', 'merged', code=code)

    def assert_nothing_is_sent_again(self):
        self.written()
        self.assertIn(f'REFUSED {S} is closed', self.close(code=1))
        self.st('ack', '--note', 'n')
        self.assertEqual(self.written(), [])

    def test_the_close_posts_the_table_that_stats_prints_after_it_and_nothing_else(self):
        hours = itertools.count()       # each entry of the history is later, so the `close` entry counts too
        clock = lambda: '2026-12-{:02d}T{:02d}:00:00Z'.format(*divmod(24 + next(hours), 24))
        with mock.patch('shared.story.records.now', clock), mock.patch('shared.github.api.GitHubApp') as github:
            self.to_pull_request()
            self.st('block', '--reason', 'DEPENDENCY', '--note', 'PRIVATE note')
            self.st('resume', '--note', 'PRIVATE note')
            self.st('sync')
            self.to_done()
            self.written()
            self.assertEqual(self.close(), f'CLOSED {S} merged\n')
        github.assert_not_called()
        stats = self.st('stats')
        self.assertIn('summary=Title 457', stats)
        [(key, text)] = self.written()
        self.assertEqual((key, text), (S, f'What {S} took:\n' + stats[stats.index('Time in minutes'):].rstrip('\n')))
        self.assertIn('    DEPENDENCY: ', text)
        for private in ('PRIVATE', 'Title'):
            self.assertNotIn(private, text)
        self.assertEqual(self.record()['table_on_board'], {'comment': self.server.activities[456][0]['id']})
        self.assert_nothing_is_sent_again()

    def test_the_record_is_closed_before_the_request_so_a_command_that_is_cut_off_posts_no_second_one(self):
        self.to_pull_request()
        self.to_done()
        self.written()
        at_the_request = []

        def cut_off(*_):
            at_the_request.append(self.record())
            raise KeyboardInterrupt
        with mock.patch.object(Paca, 'add_comment', cut_off), self.assertRaises(KeyboardInterrupt):
            self.close()
        [record] = at_the_request
        self.assertEqual((record['state'], record['blocked'], record['history'][-1]['event'], record['table_on_board']),
                         ('merged', None, 'close', {'comment': None}))
        self.assertTrue(all(session['end'] for session in record['sessions']))
        self.assertEqual(self.record(), record)
        self.assert_nothing_is_sent_again()

    def test_a_failure_is_one_line_and_the_story_is_closed_all_the_same(self):
        several_lines = b'{\n "error": "no\r\nright"\n}'
        for name, fail, arrives in (
                ('refused', lambda: self.answer_writes_with(403, several_lines), False),
                ('no answer', lambda: self.answer_writes_with(0, b''), False),
                ('an answer that was lost', lambda: setattr(self.server, 'lose', lambda paca: paca.answer(
                    502, several_lines)), True),
                ('a Story that is gone', lambda: setattr(self.server, 'meanwhile', self.server.tasks.clear), False)):
            with self.subTest(name):
                self.setUp()
                self.to_pull_request()
                self.to_done()
                self.server.writes.clear()
                comments = len(self.server.activities[456])
                fail()
                missing, closed = self.close().splitlines()
                self.assertTrue(missing.startswith(f'NOT_SHOWN the table of {S} on the board: its comment is missing '
                                                   'or not confirmed: paca '), missing)
                self.assertEqual(closed, f'CLOSED {S} merged')
                self.assertEqual((len(self.server.writes), len(self.server.activities[456]) - comments), (1, arrives))
                record = self.record()
                self.assertEqual((record['state'], record['table_on_board']), ('merged', {'comment': None}))
                self.server.writes.clear()
                self.close(code=1)
                self.st('ack', '--note', 'n')
                self.assertEqual(self.server.writes, [])

    def test_model_tokens_that_cannot_be_read_do_not_stop_the_close(self):
        self.to_pull_request()
        self.to_done()
        record = self.record()
        record['sessions'][0]['session_id'] = 's1'
        write_record(self.cfg, record)
        folder = self.cfg['conversation_folders'][record['sessions'][0]['provider']]
        Path(folder, '-a', 's1.jsonl').mkdir(parents=True)      # a folder cannot be read as a file
        self.cfg['model_prices'] = 'wrong'
        self.written()
        self.assertEqual(self.close(), f'CLOSED {S} merged\n')
        [(_, text)] = self.written()
        self.assertIn(f"  devloop-{record['sessions'][0]['role']}: not measured (a conversation file could not be read: "
                      'IsADirectoryError)', text)

    def test_a_line_that_cannot_be_read_leaves_a_role_without_work_not_measured(self):
        """The file of the hard lane's developer has a first line, one from before the Story and one from its time. The
        reviewer's own conversation is found all the same."""
        before = '2026-01-01T00:00:00.000Z'
        damaged = lambda *numbers: lambda lines: [
            b'\xff' + line if number in numbers else line for number, line in enumerate(lines)]
        half_written = lambda number: lambda lines: [*lines[:number], lines[number][:-9]]
        of_another_folder = lambda lines: [lines[0].replace(b'developer-hard', b'filter'), *damaged(0, 1)(lines[1:])]
        no_tool_calls = {**add_up_calls({'full_test_commands': ['npm test']}), **dict.fromkeys(
            ('full_test_runs', 'full_test_runs_without_change'),
            {'not_measured': 'full_test_commands in the settings is empty'})}
        not_measured = {'not_measured': 'the conversation files could not be read: UnicodeDecodeError'}
        for name, provider, change, tool_calls in (
                ('every line', 'claude_code', damaged(0, 1, 2), not_measured),
                ('the only line from the time of the Story', 'claude_code', damaged(2), not_measured),
                ('the first line of Codex', 'codex', damaged(0), not_measured),
                ('the lines after the first of Codex', 'codex', damaged(1, 2), not_measured),
                ('only half written yet', 'claude_code', half_written(2), no_tool_calls),
                ('the first line is only half written yet', 'codex', half_written(0), no_tool_calls),
                ('in a file of another folder', 'codex', of_another_folder, no_tool_calls),
                ('in a file of another form', 'codex', lambda _: [b'{"id": "s2"}\n', b'\xff\n'], no_tool_calls)):
            with self.subTest(name):
                self.setUp()
                self.to_pull_request()
                self.to_done()
                record, folder = self.record(), Path(self.tmp.name).resolve()
                for session in record['sessions']:
                    self.cfg['team'][session['role']]['workdir'] = str(folder / session['role'])
                    if session['role'] in (TeamRole.DEVELOPER_HARD, TeamRole.REVIEWER):
                        session['provider'] = provider
                write_record(self.cfg, record)
                start = record['sessions'][0]['start']
                write_file, *times = ((write_codex_file, before, before, start) if provider == 'codex' else
                                      (write_claude_code_file, before, start))
                for session_id, role in (('s1', TeamRole.REVIEWER), ('s2', TeamRole.DEVELOPER_HARD)):
                    write_file(self.cfg, session_id, folder / role, *times)
                [file] = Path(self.cfg['conversation_folders'][provider]).glob('**/*s2.jsonl')
                file.write_bytes(b''.join(change(file.read_bytes().splitlines(keepends=True))))
                self.close()
                found = {session['role']: session['session_id'] for session in self.record()['sessions']}
                self.assertEqual(found[TeamRole.REVIEWER], 's1')
                stats = json.loads(self.st('stats', '--json'))
                self.assertEqual(stats['tool_calls'][TeamRole.DEVELOPER_HARD], tool_calls)

    def test_a_story_that_a_person_takes_or_stops_just_before_the_request_stays_closed_as_merged(self):
        for change in (lambda: self.give(S, DANA), lambda: self.move(S, 'Refinement')):
            self.setUp()
            self.to_pull_request()
            self.to_done()
            self.written()
            with mock.patch('commands.story_commands.finish.show_pull_request', lambda *_, **__: change()):
                self.assertEqual(self.close(), f'CLOSED {S} merged\n')
            self.assertEqual((self.record()['state'], self.record()['blocked']), ('merged', None))
            self.assertEqual([key for key, _ in self.written()], [S])

    def test_a_close_that_is_refused_posts_nothing(self):
        self.to_pull_request()
        self.add('APPAI-470', who=[DANA])
        self.st('add-task', '--task', 'APPAI-470', '--summary', 's', '--owner', 'human', '--after-merge')
        self.st('sync')
        self.st('docs', '--head', sha(20))
        self.to_gate()
        self.merged = True
        self.st('merged')
        self.written()
        self.assertIn('HUMAN_OPEN', self.close(code=5))
        self.move('APPAI-470', 'Done')
        self.st('sync')
        self.assertIn('REPORT_PENDING field,comment', self.close(code=9))
        self.report()
        self.move(S, 'Review')
        self.assertIn('REPORT_PENDING', self.close(code=9))
        self.assertEqual(self.written(), [(S, 'Done')])
        self.assertNotIn('table_on_board', self.record())
        self.assertEqual({session['end'] for session in self.record()['sessions']}, {None})


if __name__ == '__main__':
    unittest.main()
