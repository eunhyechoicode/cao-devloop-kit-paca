"""The tool calls of a session, and the programs that its shell commands executed. The sample files are made up."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from commands.story_commands.tool_calls import (add_up_calls, count_tool_calls, executed_programs,
                                                read_claude_code_calls, read_codex_calls)
from commands.story_commands.tool_calls_by_role import tool_calls_by_role
from shared.settings import TOOL_ROLES
from shared.story.records import not_recorded
from tests.helpers.conversations import (CONTENT, claude_code_block, claude_code_tool_use, codex_command, codex_item,
                                         write_lines)

START, END = '2026-01-02T03:10:00.000Z', '2026-01-02T03:20:00.000Z'
NO_REPEATED_CALLS_OF_CODEX = not_recorded('Codex does not record a command that never ended')
READ = ('Read', {'file_path': CONTENT})
EDIT = ('Edit', {'file_path': CONTENT, 'old_string': 'a', 'new_string': 'b'})
UNKNOWN_PROGRAM = ('Bash', {'command': f'make "{CONTENT}"'})
FULL_TEST, LISTED = 'npm run test', ['npm  run test 2>&1', "make 'check all'", 'a && b', 'pytest x/*', "pytest 'y/*'",
                                     'A=1 npm t', 'A=1', 'npm ci;;', 'npm i\r', 'a\nb', '-m npm', '. ./check.sh',
                                     './run.sh']
NO_TEST_RUNS = dict.fromkeys(('full_test_runs', 'full_test_runs_without_change'),
                             not_recorded('full_test_commands in the settings is empty'))
ENDED = {'stdout': 'made-up result', 'stderr': '', 'interrupted': False, 'isImage': False, 'noOutputExpected': False}


def tool_result(time, call_id, **is_error):
    return claude_code_block(time, 'user', type='tool_result', tool_use_id=call_id, content=CONTENT, **is_error)


def bash(command):
    return 'Bash', {'command': command}


def claude_code_call(time, call_id, call, over=None, result=ENDED):
    """The entry of the call, and the one of its result when there is one."""
    tool, tool_input = call
    yield claude_code_block(time, 'assistant', type='tool_use', id=call_id, name=tool, input=tool_input)
    if over:
        yield {**tool_result(over, call_id), 'toolUseResult': result}


def codex_call(payload_type, **fields):
    """A call as Codex writes it beside the items."""
    return {'type': 'response_item', 'timestamp': START, 'payload': {'type': payload_type, **fields}}


def write_sample_files(claude_code_folder, codex_folder):
    folder = Path(claude_code_folder, '-work-clone')
    write_lines(folder / 's1.jsonl', {'type': 'mode'},
                {'type': 'user', 'timestamp': START, 'message': {'content': f'semble search {CONTENT}'}},
                claude_code_block('11:00.000', 'assistant', type='text', text='semble search x .'),
                claude_code_tool_use('09:59.999', 'c1', command='semble search before .'),
                claude_code_tool_use('10:00.000', 'c2',
                                     command=f'cd a && semble search "{CONTENT}" . | head; semble index .'),
                tool_result('10:01.000', 'c2', is_error=False),
                claude_code_tool_use('12:00.000', 'c3', command='grep -n semble a.md'),
                tool_result('12:01.000', 'c3', is_error=True),
                claude_code_tool_use('12:30.000', 'c1', entry_type='api-request-blob',      # repeats an earlier call
                                     command='semble search before .'),
                claude_code_tool_use('13:00.000', 'c4', 'Write', file_path='a', content='semble search x .\n'),
                tool_result('13:01.000', 'c4'),
                claude_code_tool_use('19:59.999', 'c5', command='chunkhound index .'),
                tool_result('20:01.000', 'c5', is_error=True),
                claude_code_tool_use('20:00.000', 'c6',
                                     command='agentsview session list; bin/devloop agentsview session get s1'),
                tool_result('20:02.000', 'c6', is_error=True))
    write_lines(folder / 's1' / 'subagents' / 'agent-1.jsonl',
                claude_code_tool_use('14:00.000', 'c7', command='semble search y .'))
    write_lines(Path(codex_folder, '2026', '01', '02', 'rollout-x-s2.jsonl'),
                codex_command('09:59.999', 'semble search before .'),
                codex_call('custom_tool_call', name='exec', input='run(load("semble search"))'),
                codex_command('10:00.000', f'semble search "{CONTENT}" .'),
                codex_call('custom_tool_call', name='exec', input='tools.write_stdin({chars:""})'),
                codex_call('function_call', name='wait', arguments='{"cell_id":"1"}'),
                codex_command('19:59.999', 'agentsview session list; chunkhound index . && chunkhound search x .'),
                codex_command('15:00.000', 'bin/devloop agentsview session list && bin/devloop agent_tools show'),
                codex_item('12:00.000', 'McpToolCall', arguments={'message': 'semble search x .'}),
                codex_item('12:00.000', 'AgentMessage', content=[{'text': 'semble search x .'}]),
                codex_item('12:00.000', 'Reasoning'), codex_item('13:00.000', 'Extension', query='semble'),
                codex_item('14:00.000', 'FileChange'), codex_command('20:00.000', 'semble search after .'))


class ToolCallsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folders = {name: str(Path(folder.name, name)) for name in ('claude_code', 'codex')}
        write_sample_files(*self.folders.values())

    def count(self, provider, session_id, end=END, full_test_commands=()):
        session = {'role': 'developer', 'provider': provider, 'session_id': session_id, 'start': START, 'end': end}
        return count_tool_calls({'conversation_folders': self.folders,
                                 'full_test_commands': list(full_test_commands)}, session)

    def test_claude_code_counts_the_calls_from_the_start_to_before_the_end_and_which_of_them_failed(self):
        self.assertEqual(self.count('claude_code', 's1'), {
            'calls': 5, 'failed_calls': 2, 'repeated_calls': 0, 'semble_executions': 3, 'chunkhound_executions': 1,
            'agentsview_executions': 0, **NO_TEST_RUNS})
        self.assertEqual(self.count('claude_code', 's1', end=None), {
            'calls': 6, 'failed_calls': 3, 'repeated_calls': 0, 'semble_executions': 3, 'chunkhound_executions': 1,
            'agentsview_executions': 2, **NO_TEST_RUNS})

    def test_a_session_without_a_call_has_each_count_as_0(self):
        self.assertEqual(self.count('claude_code', 's1', end=START), add_up_calls({'full_test_commands': []}))

    def test_codex_counts_a_call_when_it_was_made_and_none_that_only_waits(self):
        no_mark = not_recorded('Codex does not mark each call that failed')
        self.assertEqual(self.count('codex', 's2'), {
            'calls': 6, 'failed_calls': no_mark, 'repeated_calls': NO_REPEATED_CALLS_OF_CODEX, 'semble_executions': 1,
            'chunkhound_executions': 2, 'agentsview_executions': 2, **NO_TEST_RUNS})
        self.assertEqual(self.count('codex', 's2', end=None)['calls'], 7)

    def test_a_session_that_was_not_matched_or_has_no_file_is_not_measured(self):
        self.assertEqual(self.count('codex', not_recorded('no conversation file fits')),
                         not_recorded('no conversation file fits'))
        for provider in self.folders:
            self.assertEqual(self.count(provider, 's3'), not_recorded('the session has no conversation file'))

    def test_no_text_of_a_session_is_returned_or_printed(self):
        printed, line, output = io.StringIO(), f'{CONTENT} | tail', f'/bin/bash: line 1: made-up: {CONTENT}'
        write_lines(Path(self.folders['claude_code'], '-work-clone', 's7.jsonl'), *claude_code_call(
            '11:00.000', 'd1', bash(line), '11:01.000', {**ENDED, 'stdout': output}))
        write_lines(Path(self.folders['codex'], '2026', '01', '02', 'rollout-x-s7.jsonl'),
                    codex_command('11:00.000', line, 'completed', 0, aggregated_output=output))
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
            counted = [self.count('claude_code', 's1'), self.count('codex', 's2'),
                       *(self.count(provider, session_id, full_test_commands=[CONTENT]) for provider, session_id in (
                           ('claude_code', 's1'), ('claude_code', 's7'), ('codex', 's7')))]
            read = [*read_claude_code_calls(Path(self.folders['claude_code']).glob('*/s[17].jsonl'), [CONTENT.split()]),
                    *read_codex_calls(Path(self.folders['codex']).glob('*/*/*/*.jsonl'), [CONTENT.split()])]
        self.assertEqual(len(read), 16)
        self.assertEqual({program for call in read for program in call.executions}, set(TOOL_ROLES))
        self.assertNotIn(CONTENT, f'{counted}{read}{printed.getvalue()}')

    def test_a_whole_line_that_cannot_be_read_makes_the_role_not_measured_and_a_half_last_one_does_not(self):
        for provider, session_id in (('claude_code', 's1'), ('codex', 's2')):
            [path] = Path(self.folders[provider]).glob(f'**/*{session_id}.jsonl')
            before, lines = self.count(provider, session_id), path.read_bytes()
            path.write_bytes(lines + b'{"type": "assistant", ')
            self.assertEqual(self.count(provider, session_id), before)
            session = {'role': 'x', 'provider': provider, 'session_id': session_id, 'start': START, 'end': END}
            for broken, error in ((b'\xff\xfe\n', 'UnicodeDecodeError'), (b'{"type": broken}\n', 'JSONDecodeError')):
                path.write_bytes(broken + lines)
                self.assertEqual(tool_calls_by_role({'conversation_folders': self.folders}, {'sessions': [session]}), {
                    'x': not_recorded(f'a conversation file could not be read: {error}')})

    def test_a_folder_of_subagents_that_cannot_be_read_makes_the_role_not_measured(self):
        folder = Path(self.folders['claude_code'], '-work-clone', 's1', 'subagents')
        session = {'role': 'x', 'provider': 'claude_code', 'session_id': 's1', 'start': START, 'end': END}
        folder.chmod(0o300)
        self.addCleanup(folder.chmod, 0o700)
        self.assertEqual(tool_calls_by_role({'conversation_folders': self.folders}, {'sessions': [session]}), {
            'x': not_recorded('a conversation file could not be read: PermissionError')})

    def count_repeated(self, *calls, of_subagent=()):
        """`calls` and `of_subagent` are the arguments of claude_code_call() without the id."""
        folder = Path(self.folders['claude_code'], '-work-clone')
        for path, name, made in ((folder / 's4.jsonl', 'c', calls),
                                 (folder / 's4' / 'subagents' / 'agent-1.jsonl', 'a', of_subagent)):
            write_lines(path, *(entry for number, (time, *call) in enumerate(made)
                                for entry in claude_code_call(time, f'{name}{number}', *call)))
        counted = self.count('claude_code', 's4')
        self.assertNotIn(CONTENT, str(counted))
        return counted['repeated_calls']

    def count_repeated_in_turn(self, *calls):
        """Each of the calls has its result before the next one is made."""
        return self.count_repeated(*((f'11:{number}0.000', call, f'11:{number}5.000')
                                     for number, call in enumerate(calls)))

    def test_a_call_is_repeated_when_nothing_may_have_changed_since_the_same_call(self):
        output_file = '/x/s0/tasks/b1.output'
        for name, calls, repeated in (
                ('the same twice', [READ, READ], 1), ('three times', [READ, READ, READ], 2),
                ('another input', [READ, ('Read', {**READ[1], 'limit': 5})], 0),
                ('another tool', [READ, ('Grep', READ[1])], 0),
                ('a reading call between', [READ, bash('git rev-parse HEAD'), READ], 1),
                ('a git command that may write between', [READ, bash('git diff'), READ], 0),
                ('an edit between', [READ, EDIT, READ], 0), ('and once more', [READ, EDIT, READ, READ], 1),
                ('an edit before', [EDIT, READ, READ], 1),
                ('a request to an address between', [READ, ('WebFetch', {'url': CONTENT, 'prompt': 'a'}), READ], 0),
                ('an unknown program between', [READ, UNKNOWN_PROGRAM, READ], 0),
                ('an unknown program twice', [UNKNOWN_PROGRAM, UNKNOWN_PROGRAM], 1),
                ('a run of the tests twice', [bash('python3 -m unittest 2>&1 | tail -5')] * 2, 1),
                ('a git command twice', [bash('git diff --stat')] * 2, 1),
                ('a file with the name of the folder twice', [('Read', {'file_path': '/x/tasks.py'})] * 2, 1),
                ('asked between', [READ, ('Read', {'file_path': output_file}), bash(f'cat {output_file}'),
                                   bash('wait b1'), READ], 1),
                ('asked and something else between', [READ, bash(f'cat {output_file}; make a'), READ], 0),
                ('waited and something else between', [READ, bash('wait b1; make a'), READ], 0)):
            with self.subTest(name):
                self.assertEqual(self.count_repeated_in_turn(*calls), repeated)

    def test_a_call_that_may_ask_how_a_command_goes_is_not_counted(self):
        """The command can be from before a /clear, so that no call of the session shows it."""
        for call in (
                ('Read', {'file_path': '/tmp/x/s0/tasks/b1.output'}), ('Read', {'file_path': '/x/tasks//b1.output'}),
                ('Read', {'file_path': 'b1.output'}), ('Grep', {'pattern': 'a', 'path': '/x/s0/tasks'}),
                ('Grep', {'pattern': 'a', 'path': '/tmp/x'}), bash('cat /tmp/x/s0/tasks/b1.output'),
                bash('tail -n 5 "/tmp/x/s0/tasks/b1.output" 2> /dev/null'), bash('cat /x/tasks//b1.output'),
                bash('cat /x/s0/tasks/b1.output | tail -5'), bash('tail b1.output'), bash('tail b1.out"put"'),
                bash('ls -l /x/s0/"tas"ks'), bash('ls -l "/t"mp/x'), bash('cat /x/s0/b1*'), bash('cat /x/s0/b?'),
                bash('cat /x/s0/b[1]'), bash('wait b1'), bash('wait b1;'), bash('wait  "b1" b2'), bash('sleep 5'),
                # a line that is not known as a whole
                bash('cat < a'), bash('F=a; cat $F'), bash("cat <<EOF\ndon't\nEOF"),
                # one that does something else too
                bash('cat /x/s0/tasks/b1.output; cat a'), bash('cat a b1.output'), bash('wait b1; make a')):
            with self.subTest(call):
                self.assertEqual(self.count_repeated_in_turn(call, call), 0)

    def test_a_call_lies_between_all_later_ones_when_it_is_not_known_to_be_over(self):
        in_background, unknown = {**ENDED, 'backgroundTaskId': 'b1'}, {**ENDED, 'a new key': 1}
        for call, result, repeated in (
                (UNKNOWN_PROGRAM, ENDED, 1), (UNKNOWN_PROGRAM, {**ENDED, 'gitOperation': {}}, 1),
                (UNKNOWN_PROGRAM, 'Error: Exit code 1\nmade up', 1), (bash('cd a && make 2>&1 | tail -5'), ENDED, 1),
                (UNKNOWN_PROGRAM, in_background, 0), (bash('tail -f a'), in_background, 0),
                (UNKNOWN_PROGRAM, unknown, 0), (UNKNOWN_PROGRAM, {}, 0), (UNKNOWN_PROGRAM, None, 0),
                (UNKNOWN_PROGRAM, {**ENDED, 'interrupted': True}, 0), (UNKNOWN_PROGRAM, 'Error: made up', 0),
                (('mcp__x__send', {'to': CONTENT}), 'made up', 0), (('Agent', {'prompt': CONTENT}), ENDED, 0),
                *((bash(line), ENDED, 0) for line in (
                    'job & echo on', 'job \\|&', 'job \\<&', 'job \\>&', 'job \\&&', 'job 2\\>&1', 'job 2>&1&',
                    "sh -c 'job &'", 'coproc job', 'cop\\\nroc job', 'echo a > >(job)', 'true <(job)',
                    'true <\\\n(job)'))):
            for made, over in (('10:10.000', '10:20.000'), ('09:10.000', '09:20.000')):     # also before the start
                with self.subTest(call, result=result, made=made):
                    self.assertEqual(self.count_repeated((made, call, over, result), ('11:00.000', READ, '11:01.000'),
                                                         ('12:00.000', READ, '12:01.000')), repeated)
        self.assertEqual(self.count_repeated(('11:00.000', UNKNOWN_PROGRAM, '11:01.000', in_background),
                                             ('12:00.000', UNKNOWN_PROGRAM, '12:01.000', in_background)), 0)

    def test_a_change_lies_between_two_calls_when_it_was_not_over_before_the_first_or_was_made_by_the_second(self):
        for made, over, repeated in (
                ('10:10.000', '10:59.999', 1), ('10:10.000', '11:00.000', 0), ('10:10.000', None, 0),
                ('11:00.000', '11:00.000', 0), ('12:00.000', '12:00.001', 0), ('12:00.001', '12:00.002', 1),
                ('09:10.000', '09:20.000', 1), ('09:10.000', '11:30.000', 0), ('09:10.000', None, 0)):
            with self.subTest(made=made, over=over):
                reads = [(time, READ, time) for time in ('11:00.000', '12:00.000')]
                self.assertEqual(self.count_repeated((made, EDIT, over), *reads), repeated)
                self.assertEqual(self.count_repeated(*reads, of_subagent=[(made, EDIT, over)]), repeated)

    def test_a_call_of_a_subagent_is_repeated_and_one_from_before_the_start_is_no_earlier_call(self):
        self.assertEqual(self.count_repeated(('11:00.000', READ), of_subagent=[('12:00.000', READ)]), 1)
        self.assertEqual(self.count_repeated(('11:00.000', READ), ('11:30.000', EDIT, '11:31.000'),
                                             of_subagent=[('12:00.000', READ)]), 0)
        self.assertEqual(self.count_repeated(('09:59.999', READ), ('11:00.000', READ)), 0)
        self.assertEqual(self.count_repeated(('09:59.999', READ), ('11:00.000', READ), ('12:00.000', READ)), 1)

    def test_a_failed_read_whose_path_is_no_text_is_counted(self):
        write_lines(Path(self.folders['claude_code'], '-work-clone', 's5.jsonl'),
                    claude_code_tool_use('11:00.000', 'c1', 'Read', file_path=None),
                    tool_result('11:00.001', 'c1', is_error=True))
        self.assertEqual(self.count('claude_code', 's5'), {
            **add_up_calls({'full_test_commands': []}), 'calls': 1, 'failed_calls': 1})

    def test_a_shell_call_whose_command_is_missing_or_no_text_is_counted_and_may_have_changed_something(self):
        for tool_input in ({'command': 7}, {'command': ['npm run test']}, {'command': None}, {}):
            for is_error in (True, False):
                with self.subTest(tool_input, is_error=is_error):
                    write_lines(Path(self.folders['claude_code'], '-work-clone', 's5.jsonl'),
                                *claude_code_call('11:00.000', 'c1', READ, '11:01.000'),
                                claude_code_tool_use('12:00.000', 'c2', **tool_input),
                                {**tool_result('12:01.000', 'c2', is_error=is_error), 'toolUseResult': ENDED},
                                *claude_code_call('13:00.000', 'c3', READ, '13:01.000'))
                    self.assertEqual(self.count('claude_code', 's5', full_test_commands=[FULL_TEST]), {
                        **add_up_calls({'full_test_commands': [FULL_TEST]}), 'calls': 3,
                        'failed_calls': int(is_error)})

    def test_the_repeated_calls_of_codex_are_not_measured_when_it_made_a_call(self):
        line = f'cat "{CONTENT}"'
        waits = codex_call('custom_tool_call', name='exec', input='tools.write_stdin({chars:""})')
        again = codex_command('13:00.000', line)
        for name, between in (('the same twice', []), ('a reading call', [codex_command('12:00.000', 'ls')]),
                              ('an edit', [codex_item('12:00.000', 'FileChange')]), ('asked again', [waits, waits]),
                              ('an unknown program', [codex_command('12:00.000', 'make')])):
            for first_at in ('11:00.000', '09:00.000'):
                with self.subTest(name, first_at=first_at):
                    write_lines(Path(self.folders['codex'], '2026', '01', '02', 'rollout-x-s4.jsonl'),
                                codex_command(first_at, line), *between, again)
                    self.assertEqual(self.count('codex', 's4')['repeated_calls'], NO_REPEATED_CALLS_OF_CODEX)
        self.assertEqual(self.count('codex', 's4', end=START)['repeated_calls'], 0)

    def count_test_runs(self, *calls, of_subagent=()):
        """(the full test runs, those without a change)"""
        folder = Path(self.folders['claude_code'], '-work-clone')
        for path, name, made in ((folder / 's6.jsonl', 'c', calls),
                                 (folder / 's6' / 'subagents' / 'agent-1.jsonl', 'a', of_subagent)):
            write_lines(path, *(entry for number, (time, *call) in enumerate(made)
                                for entry in claude_code_call(time, f'{name}{number}', *call)))
        counted = self.count('claude_code', 's6', full_test_commands=LISTED)
        return counted['full_test_runs'], counted['full_test_runs_without_change']

    def count_test_runs_of_codex(self, *items):
        write_lines(Path(self.folders['codex'], '2026', '01', '02', 'rollout-x-s6.jsonl'), *items)
        counted = self.count('codex', 's6', full_test_commands=LISTED)
        return counted['full_test_runs'], counted['full_test_runs_without_change']

    def test_a_full_test_run_is_without_a_change_when_nothing_may_have_changed_since_the_one_before(self):
        run, one_file, changing = bash(FULL_TEST), bash(f'{FULL_TEST} a.test'), bash(f'sed -i s/a/b/ a; {FULL_TEST}')
        for name, calls, counted in (
                ('after nothing', [run, run, run], (3, 2)), ('after an edit', [run, EDIT, run], (2, 0)),
                ('and once more', [run, EDIT, run, run], (3, 1)), ('only one', [EDIT, run], (1, 0)),
                ('after a git checkout', [run, bash('git checkout a'), run], (2, 0)),
                ('after one test file', [run, one_file, run], (2, 0)), ('one test file', [one_file, one_file], (0, 0)),
                ('after a read', [run, READ, bash('tail a'), run], (2, 1)),
                ('another listed one', [run, bash('make "check all" | tail -5'), run], (3, 2)),
                ('with a change in its line', [run, changing, run], (2, 0)),
                ('with a cd in its line', [run, bash(f'cd a && {FULL_TEST}'), run], (3, 0)),
                ('two in a line', [bash(f'{FULL_TEST}; {FULL_TEST} | tail -5'), run], (2, 1)),
                ('two in a line with a cd', [bash(f'{FULL_TEST}; cd a; {FULL_TEST}')], (1, 0)),
                ('two in a line with a change', [bash(f'{FULL_TEST}; make a; {FULL_TEST}')], (0, 0))):
            with self.subTest(name):
                self.assertEqual(self.count_test_runs(*((f'11:{number}0.000', call, f'11:{number}5.000')
                                                        for number, call in enumerate(calls))), counted)

    def test_a_change_at_the_same_time_or_with_no_known_end_lies_between_two_full_test_runs(self):
        runs = [(time, bash(FULL_TEST), time) for time in ('11:00.000', '12:00.000')]
        for made, over, without_change in (
                ('10:10.000', '10:59.999', 1), ('10:10.000', None, 0), ('11:00.000', '11:00.000', 0),
                ('11:30.000', '11:31.000', 0), ('12:00.000', '12:00.001', 0), ('12:00.001', None, 1)):
            with self.subTest(made=made, over=over):
                self.assertEqual(self.count_test_runs(*runs, of_subagent=[(made, EDIT, over)]), (2, without_change))

    def test_a_command_is_a_full_test_run_when_its_words_are_those_of_a_listed_one_and_it_is_known_to_have_run(self):
        failed, interrupted = 'Error: Exit code 1\nmade up', {**ENDED, 'interrupted': True}
        no_match = {**ENDED, 'returnCodeInterpretation': 'No matches found'}
        for line, of_ended, of_failed in (
                (FULL_TEST, 1, 1), (f'{FULL_TEST} > /dev/null 2>&1', 1, 1), ('npm "run"  test | grep a', 1, 1),
                (f'cd a && {FULL_TEST}', 1, 0), (f'cd "a b"\n{FULL_TEST};', 1, 0), (f'{FULL_TEST} && ls', 1, 1),
                (f'cd a && {FULL_TEST}; ls', 0, 0), (f'{FULL_TEST} || {FULL_TEST}', 1, 1), ("pytest 'y/*'", 1, 1),
                # the first one can end the shell with success, so that the second one never starts
                *((f'. ./check.sh{sign}. ./check.sh', 1, 1) for sign in ('; ', ' && ', '\n')),
                *((other, 0, 0) for other in (
                    f'{FULL_TEST} a', f'/x/{FULL_TEST}', f'A=1 {FULL_TEST}', 'npm run', "npm 'run test'", 'a && b',
                    f"{FULL_TEST} '2>&1'", f'{FULL_TEST} > a', f'{FULL_TEST} &', f'({FULL_TEST})', f'{FULL_TEST} $A',
                    f'echo {FULL_TEST}', f'echo "{FULL_TEST}"', f'ls || {FULL_TEST}',
                    "pytest 'x/*'", 'pytest x/*', 'pytest y/*',     # zsh starts none when no file fits
                    f'if ls\nthen\n{FULL_TEST}\nfi', f'exit 0; {FULL_TEST}', f'A=1 exit; {FULL_TEST}',
                    f'cat <<EOF\n{FULL_TEST}\nEOF', f'{FULL_TEST};;', f'{FULL_TEST}; ;', f'{FULL_TEST}\n;',
                    f'{FULL_TEST}; [[ x', f'{FULL_TEST} | [[ a -eq ]]', f'A=1 >/dev/null exit 0; {FULL_TEST}',
                    f'A=1 2>&1 exit 0; {FULL_TEST}', f'{FULL_TEST} \\ ', f'{FULL_TEST}\r', f'{FULL_TEST}\xa0',
                    f'\xa0{FULL_TEST}', f'"exit" 0; {FULL_TEST}', f'hash -p /x npm; {FULL_TEST}', f'echo \\a; {FULL_TEST}',
                    f'{FULL_TEST}; in x', f'{FULL_TEST} | in', f'-m pytest | {FULL_TEST}', f'+x | {FULL_TEST}',
                    f'make a\n{FULL_TEST};', f'{FULL_TEST} && make a', f'git checkout a && {FULL_TEST}',
                    f'cd; {FULL_TEST}', f'cd a b; {FULL_TEST}', f'cd -P a; {FULL_TEST}', "make 'check  all'",
                    'A=1 npm t', 'A=1', '-m npm',
                    'npm ci', 'npm ci;;', 'npm i', 'a', 'b', 'a\nb'))):
            with self.subTest(line):
                for result, runs in ((ENDED, of_ended), (failed, of_failed), (interrupted, of_failed),
                                     (no_match, of_failed), ({**ENDED, 'backgroundTaskId': 'b1'}, of_failed),
                                     ({**ENDED, 'a new key': 1}, 0),
                                     ('Error: refused', 0), (None, 0),
                                     ('Error: Exit code 127\nmade up', 0), ('Error: Exit code 126', 0)):
                    self.assertEqual(self.count_test_runs(('11:00.000', bash(line), '11:01.000', result))[0], runs,
                                     result)
                self.assertEqual(self.count_test_runs(('11:00.000', bash(line)))[0], 0)     # it has no result
                for ending, runs in ((('completed', 0), of_ended), (('failed', 1), of_failed), (('declined', -1), 0),
                                     (('failed', 127), 0), (('failed', None), 0)):
                    self.assertEqual(self.count_test_runs_of_codex(codex_command('11:00.000', line, *ending)),
                                     (runs, 0), ending)
        for command in (['/bin/python3', '-lc', FULL_TEST], ['/bin/bash', 'a.sh', FULL_TEST], [FULL_TEST]):
            self.assertEqual(self.count_test_runs_of_codex(codex_item(
                '11:00.000', 'CommandExecution', command=command, status='completed', exit_code=0)), (0, 0), command)

    def test_a_run_whose_failed_start_the_line_can_hide_does_not_count_when_the_output_has_the_message_for_it(self):
        piped, not_found = f'{FULL_TEST} | tail -5', '/bin/bash: line 1: npm: command not found'
        for line, output, runs in (
                *((piped, message, 0) for message in (
                    not_found, 'bash: npm: command not found', f'made up\n{not_found}\nmade up',
                    '(eval):1: command not found: npm', '/bin/zsh:1: command not found: npm',
                    'zsh: command not found: npm', f'{not_found}\r\nmade up', '(eval):1: command not found: npm\r\n',
                    # the file that the shell found for the name
                    '/bin/bash: line 1: bin/npm: Permission denied',
                    '/bin/bash: line 1: /x/a b/npm: cannot execute: required file not found',
                    '/bin/bash: /x/npm: /x/sh^M: bad interpreter: No such file or directory',
                    '(eval):1: /x/npm: bad interpreter: /x/sh: no such file or directory')),
                *(('./run.sh 2>&1 | grep a', message, 0) for message in (
                    '/bin/bash: line 1: ./run.sh: No such file or directory',
                    '/bin/bash: line 1: ./run.sh: Permission denied',
                    '/bin/bash: line 1: ./run.sh: cannot execute: required file not found',
                    '/bin/bash: line 1: ./run.sh: Not a directory', '/bin/bash: line 1: ./run.sh: Is a directory',
                    '/bin/bash: line 1: ./run.sh: cannot execute binary file: Exec format error',
                    '/bin/bash: ./run.sh: cannot execute binary file', '(eval):1: exec format error: ./run.sh',
                    '(eval):1: no such file or directory: ./run.sh', '(eval):1: permission denied: ./run.sh',
                    '(eval):1: ./run.sh: bad interpreter: /x/sh: no such file or directory')),
                # the tests did run, and these are words of theirs
                *((piped, words, 1) for words in (
                    'npm: command not found', f'ok 1 {not_found}', f'  {not_found}', 'sh: npm: command not found',
                    './a.bash: line 1: npm: command not found', '/bin/bash: line 1: eslint: command not found',
                    '(eval):1: command not found: eslint', '(eval):1: command not found: npm-a',
                    'bash: npm: all 12 tests passed', 'bash: npm: command not found fixture passed',
                    'zsh:1: test passed: npm', 'zsh:1: a test: command not found: npm',
                    'bash: npm: a test: Permission denied', '/bin/bash: line 1: /x/npm-a: Permission denied',
                    '/bin/bash: line 1: /x/a-npm: Permission denied', '(eval):1: permission denied: /x/npm')),
                # a listed program with a folder has no other one before it
                ('./run.sh | tail -5', '/bin/bash: line 1: /x/./run.sh: Permission denied', 1),
                (f'{FULL_TEST} 2>/dev/null | tail -5', '', 1),      # the line hides the message
                (f'make "check all" | tail -5; {FULL_TEST} | tail -5', not_found, 1),       # make was started
                # the exit code of the line is that of another command, also when the program could not start
                *((line, output, runs) for line in (
                    f'{FULL_TEST}; ls', f'{FULL_TEST}\nls', f'{FULL_TEST} || ls', f'{FULL_TEST} && ls || pwd',
                    f'{FULL_TEST} && ls; pwd', f"{FULL_TEST}; grep 'a | b' c")
                  for output, runs in ((not_found, 0), ('made up', 1))),
                # it is not, so the program did start, and the output is not asked
                *((line, not_found, 1) for line in (
                    FULL_TEST, f'{FULL_TEST};', f'{FULL_TEST}\n', f'{FULL_TEST} &&\nls', f'{FULL_TEST} && ls | tail -5',
                    f"{FULL_TEST} && grep 'a || b; c' d", f'ls | {FULL_TEST}'))):
            with self.subTest(line, output=output):
                for result in ({**ENDED, 'stdout': output}, {**ENDED, 'stdout': '', 'stderr': output},
                               f'Error: Exit code 1\n{output}'):
                    self.assertEqual(self.count_test_runs(('11:00.000', bash(line), '11:01.000', result))[0], runs,
                                     result)
                self.assertEqual(self.count_test_runs_of_codex(codex_command(
                    '11:00.000', line, 'completed', 0, aggregated_output=output)), (runs, 0))
        # only the first file is missing: the exit code of the line is that of the last run
        missing = {**ENDED, 'stdout': '/bin/bash: line 1: ./run.sh: No such file or directory'}
        for line, runs in (('./run.sh; cd app; ./run.sh', 1), ('./run.sh; cd app; ./run.sh; ls', 0)):
            self.assertEqual(self.count_test_runs(('11:00.000', bash(line), '11:01.000', missing))[0], runs, line)

    def test_a_full_test_run_behind_another_command_of_its_line_may_have_started_as_late_as_the_line_ended(self):
        for line, made, without_change in (
                (f'cat a; {FULL_TEST}', '12:02.000', 0), (f'cat a; {FULL_TEST}', '12:10.001', 1),
                (f'{FULL_TEST}; cat a', '12:02.000', 1)):
            with self.subTest(line, made=made):
                self.assertEqual(self.count_test_runs(
                    ('11:00.000', bash(FULL_TEST), '11:01.000'), ('12:00.000', bash(line), '12:10.000'),
                    of_subagent=[(made, EDIT, '12:11.000')]), (2, without_change))
                # the same when the other run is made after this line, and before it ends
                self.assertEqual(self.count_test_runs(
                    ('12:00.000', bash(line), '12:10.000'),
                    of_subagent=[('12:01.000', bash(FULL_TEST), '12:01.500'), (made, EDIT, '12:11.000')]),
                    (2, without_change))

    def test_the_full_test_runs_without_a_change_of_codex_are_not_measured_from_two_on(self):
        run = codex_command('11:00.000', FULL_TEST)
        for name, between, runs in (
                ('nothing', [], 2), ('an edit', [codex_item('12:00.000', 'FileChange')], 2),
                ('a git checkout', [codex_command('12:00.000', 'git checkout a')], 2),
                ('one test file', [codex_command('12:00.000', f'{FULL_TEST} a.test')], 2),
                ('a third one', [codex_command('12:00.000', FULL_TEST)], 3)):
            with self.subTest(name):
                self.assertEqual(self.count_test_runs_of_codex(run, *between, codex_command('13:00.000', FULL_TEST)),
                                 (runs, NO_REPEATED_CALLS_OF_CODEX))
        self.assertEqual(self.count_test_runs_of_codex(codex_item('12:00.000', 'FileChange'), run), (1, 0))

    def test_without_a_right_setting_the_full_test_runs_are_not_measured(self):
        wrong = not_recorded('full_test_commands in the settings is wrong: `bin/devloop workplace check` says where')
        none_can_match = not_recorded('no text of full_test_commands in the settings can match a command: '
                                      '`bin/devloop workplace check` says why')
        for setting, why in (([], NO_TEST_RUNS['full_test_runs']), ([1], wrong),
                             (['cd a && npm test', 'npm test | tail -5'], none_can_match)):
            for provider, session_id in (('claude_code', 's1'), ('codex', 's2')):
                for end in (START, END):        # without a call and with some
                    counted = self.count(provider, session_id, end, setting)
                    self.assertEqual((counted['full_test_runs'], counted['full_test_runs_without_change']), (why, why))

    def test_a_program_is_executed_when_a_command_of_the_line_begins_with_it(self):
        for line, times in (
                ('semble search x .', 1), ('A=1 B="x y" /opt/bin/semble search x .', 1), ('cd a &&semble x|head', 1),
                ('semble a & semble b; semble c || semble d\nsemble e', 5), ('ls && \\\n  semble search x .', 1),
                ('for x in a b; do semble search "$x" .; done', 1), ('if ! semble a; then (semble b); fi', 2),
                ('found=$(semble search x .)', 1), ('cat > a <<EOF && semble search x .\nsemble y\nEOF\nsemble z', 2),
                ('echo semble; grep -rn semble . | wc -l; which semble', 0),
                ("grep -E 'a|semble' b; echo \"; semble\"", 0),
                ('grep a\\|semble b', 0), ('ls  # not; semble x', 0), ('cd semble; cat ./semble/a semble.md', 0),
                ("python3 - <<'EOF'\nsemble search x .\nEOF", 0), ("# don't\nsemble x; echo 'a'", 1),
                ('git commit -m "$(cat <<\'EOF\'\nThe "new" way, don\'t:\nsemble search x .\nEOF\n)"', 0),
                ('echo "$(semble search foo .)"', 1), ('x="$(semble search a .)"', 1), ('"semble" search foo .', 1),
                ('tools=(semble chunkhound)', 0), ("cat <<'END EXAMPLE'\nsemble x\nEND EXAMPLE\nsemble y", 1),
                ('A="$(cat k)" semble x', 1), ('echo "$(date)" semble', 0), ('T="/opt/bin/semble"; ls', 0),
                ('echo "$(grep \'a; semble\' b)" "\\$(semble x)"', 0)):
            with self.subTest(line):
                self.assertEqual(list(executed_programs(line)).count('semble'), times)

    def test_a_look_through_devloop_is_an_execution_of_agentsview_and_no_other_command_of_devloop_is(self):
        for line, times in (
                ('bin/devloop agentsview session list', 1), ('devloop agentsview session list | head', 1),
                ('cd kit && A=1 "/opt/kit/bin/devloop" agentsview session get s1', 1),
                ('echo "$(bin/devloop agentsview session list)"', 1),
                ('bin/devloop agentsview session list; agentsview session list', 2),
                ('bin/devloop agent_tools show --role agentsview', 0),
                ('bin/devloop\nls agentsview', 0), ('echo bin/devloop agentsview', 0),
                ('other_devloop agentsview', 0)):
            with self.subTest(line):
                self.assertEqual(list(executed_programs(line)).count('agentsview'), times)


if __name__ == '__main__':
    unittest.main()
