"""What devloop story tells about a Story without changing it: the minutes by step that stats counts, and its
table of the whole Story, and the finished Stories side by side."""
import json
import unittest
from pathlib import Path
from unittest import mock

from shared.story.records import record_path, write_record
from tests.helpers.conversations import (CONTENT, claude_code_block, claude_code_entry, claude_code_tool_use,
                                         codex_command, write_lines)
from tests.helpers.old_kit import WITH_DEVLOOP, WITH_UNDERSCORE, record_with_old_names
from tests.helpers.story import S, StoryCase
NO_TEST_RUNS = ', '.join(f'{name} not measured (full_test_commands in the settings is empty)'
                         for name in ('full test runs', 'full test runs without change'))


class StatsTest(StoryCase):
    def test_minutes_by_step_and_who_sent_it_back(self):
        self.open()
        self.add('APPAI-457')
        self.st('sync')
        data = self.record()
        at = lambda minute: f'2026-12-17T03:{minute:02d}:00Z'
        step = lambda minute, status: {'at': at(minute), 'event': 'task', 'task': 'APPAI-457', 'status': status}
        data['history'] = [{'at': at(0), 'event': 'open'}, step(1, 'implementing'), step(5, 'review'),
                           step(7, 'filter'),
                           {'at': at(8), 'event': 'review', 'task': 'APPAI-457', 'stage': 'filter', 'verdict': 'FAIL',
                            'head': 'a'},
                           step(8, 'fixing'), step(10, 'review'), step(11, 'filter'),
                           step(12, 'done'),
                           {'at': at(20), 'event': 'merged'}]
        write_record(self.cfg, data)
        out = self.st('stats').splitlines()
        self.assertEqual(out[0], f'STATS {S} minutes=20.0 reviews_failed=1')
        self.assertEqual(out[1], 'APPAI-457 implementing=4.0 review=3.0 filter=2.0 fixing=2.0 '
                                 'failed=filter summary=Title 457')
        self.assertEqual(out[2], 'TOTAL implementing=4.0 review=3.0 filter=2.0 fixing=2.0')



def at(minute):
    return f'2026-12-17T03:{minute:02d}:00Z'


def entry(minute, event, **fields):
    return {'at': at(minute), 'event': event, **fields}


def step(minute, status):
    return entry(minute, 'task', task='APPAI-457', status=status)


def review(minute, stage, verdict, head):
    return entry(minute, 'review', task='APPAI-457', stage=stage, verdict=verdict, head=head)


def result(minute, stage, verdict):
    return entry(minute, 'pr-result', stage=stage, verdict=verdict, head='c')


def team_task(key, lane, rounds):
    return {'key': key, 'summary': 'PRIVATE summary', 'owner': 'ai', 'lane': lane, 'rounds': rounds, 'status': 'done'}


HISTORY = [
    entry(2, 'open'), step(3, 'implementing'), step(7, 'review'), review(9, 'review', 'FAIL', 'a'),
    step(9, 'filter'), review(12, 'filter', 'FAIL', 'a'), step(12, 'fixing'), step(17, 'review'),
    review(18, 'review', 'FAIL', 'b'), step(18, 'filter'), review(19, 'filter', 'PASS', 'b'), step(19, 'done'),
    entry(20, 'block', reason='DEPENDENCY', note='PRIVATE note'),
    entry(26, 'resume', reason='DEPENDENCY', note='PRIVATE note'),
    entry(26, 'verify'), result(28, 'verify', 'FAIL'), result(28, 'verify', 'FAIL'), result(28, 'verify', 'FAIL'),
    entry(28, 'verify'), result(33, 'verify', 'PASS'), result(41, 'final', 'FAIL'), result(41, 'final', 'PASS'),
    entry(41, 'armed'), entry(50, 'merged')]
FULL_RECORD = {
    'story': S, 'summary': 'PRIVATE summary', 'why': 'PRIVATE why', 'state': 'merged', 'history': HISTORY,
    'tasks': [team_task('APPAI-457', 'normal', 1), team_task('APPAI-458', 'hard', 4), team_task('APPAI-459', 'hard', 0),
              *(team_task(f'APPAI-{n}', None, 0) for n in range(460, 466))],
    'pr_results': [{'stage': 'final', 'verdict': 'PASS', 'report': '/PRIVATE/report.md'}],
    'blocked': {'reason': 'AFTER_MERGE', 'note': 'PRIVATE note', 'answer': 'PRIVATE answer'},
    'merged': {'head': 'c'}, 'merged_size': {'additions': 120, 'deletions': 45, 'changed_files': 0},
    'clearing': {'state': 'cleared', 'asked_at': at(0)},
    'settings': {'kit_commit': 'abc123', 'agent_tools': ['semble', 'agentsview'], 'team': {
        'conductor': {'model': 'model-1', 'effort': 'high'},
        'developer': {'not_recorded': 'the role is not there'}}}}


class StoryTableTest(StoryCase):
    def stats(self, record, *args):
        write_record(self.cfg, record)
        return self.st('stats', *args)

    def table(self, record):
        """What stands after the lines for the tasks."""
        lines = self.stats(record).splitlines()
        return lines[next(n for n, line in enumerate(lines) if line.startswith('TOTAL ')) + 1:]

    def test_the_table_has_each_value_of_the_record(self):
        self.assertEqual(self.table(FULL_RECORD), '''\
Time in minutes
  total: 50.0
  writing: 4.0
  fixing: 5.0
  review: 3.0
  filter: 4.0
  build and test of the pull request: 7.0
  final review: 8.0
  waiting for the merge: 9.0
  stopped: 6.0
    DEPENDENCY: 6.0
  team preparation: 2.0
  the rest: 2.0
Counts
  tasks in the normal lane: 1
  tasks in the hard lane: 2
  tasks without a lane: 6
  failed reviews: 2
  failed filters: 1
  fix rounds: 5
  failed verifies: 3
  change requests of the final review: 1
  failed reviews that the filter turned into a pass: 1
Size of the pull request
  lines added: 120
  lines removed: 45
  files changed: 0
Model tokens
  each role: not measured (the record is older than this value)
Tool calls
  each role: not measured (the record is older than this value)
Settings at the start
  commit of the kit: abc123
  model and effort of devloop-conductor: model-1, high
  model and effort of devloop-developer: not measured (the role is not there)
  agent tools: semble, agentsview'''.splitlines())

    def test_a_record_of_an_older_kit_says_what_it_lacks(self):
        older = {name: value for name, value in FULL_RECORD.items()
                 if name not in ('clearing', 'merged_size', 'settings')}
        why = 'not measured (the record is older than this value)'
        table = self.table(older)
        self.assertEqual([line for line in table if 'not measured' in line], [
            f'  {name}: {why}' for name in ('team preparation', 'lines added', 'lines removed', 'files changed',
                                            'each role', 'each role', 'commit of the kit',
                                            'model and effort of each role', 'agent tools')])
        self.assertIn('  total: 48.0', table)

    def test_what_is_not_there_yet_or_was_left_out_has_its_own_reason(self):
        for clearing, why in ((None, 'there was no clearing before the Story'),
                              ({'state': 'skipped'}, 'the clearing before the Story was skipped')):
            record = {**FULL_RECORD, 'clearing': clearing, 'merged': None, 'merged_size': None,
                      'settings': {**FULL_RECORD['settings'], 'agent_tools': []}}
            table = self.table(record)
            self.assertIn(f'  team preparation: not measured ({why})', table)
            self.assertIn('  lines added: not measured (the Story is not merged)', table)
            self.assertIn('  agent tools: none', table)

    def test_json_is_one_object_with_the_same_values_and_nothing_from_a_session(self):
        printed = self.stats({**FULL_RECORD, 'clearing': None}, '--json')
        self.assertEqual(json.loads(printed), {
            'version': 6, 'story': S, 'total_seconds': 48 * 60,
            'part_seconds': {
                'team_preparation': {'not_measured': 'there was no clearing before the Story'}, 'implementing': 240,
                'fixing': 300, 'review': 180, 'filter': 240, 'build_and_test': 420, 'final_review': 480,
                'waiting_for_merge': 540, 'stopped': 360, 'rest': 120},
            'stopped_seconds': {'DEPENDENCY': 360},
            'counts': {'tasks_by_lane': {'normal': 1, 'hard': 2}, 'tasks_without_lane': 6, 'failed_reviews': 2,
                       'failed_filters': 1, 'failed_reviews_passed_by_filter': 1, 'fix_rounds': 5,
                       'failed_verifies': 3, 'failed_final_reviews': 1},
            'size': {'additions': 120, 'deletions': 45, 'changed_files': 0},
            'model_tokens': {'not_measured': 'the record is older than this value'},
            'tool_calls': {'not_measured': 'the record is older than this value'},
            'settings': {'kit_commit': 'abc123', 'agent_tools': ['semble', 'agentsview'], 'team': {
                'conductor': {'model': 'model-1', 'effort': 'high'},
                'developer': {'not_measured': 'the role is not there'}}},
            'settings_changes': []})
        self.assertNotIn('PRIVATE', printed)

    def record_with_sessions(self):
        write_lines(Path(self.cfg['conversation_folders']['claude_code'], '-a', 's1.jsonl'),
                    claude_code_entry('05:00.000', 'm1', 'model-1', (1000, 2500, 40000, 600), 500),
                    claude_code_entry('06:00.000', 'm2', 'model-1', (7, 7, 7, 7), 7))       # at the end
        start, end = '2026-01-02T03:00:00.000Z', '2026-01-02T03:06:00.000Z'
        return {**FULL_RECORD, 'sessions': [
            {'role': 'developer', 'provider': 'claude_code', 'session_id': 's1', 'start': start, 'end': end},
            {'role': 'filter', 'provider': 'claude_code', 'start': start, 'end': None,
             'session_id': {'not_recorded': 'no conversation file fits'}}]}

    def test_the_table_and_the_json_have_the_model_tokens_of_each_role_and_an_estimate_of_the_cost(self):
        record = self.record_with_sessions()
        no_price = 'no price in the settings for model-1: input, cache_write_5m, cache_write_1h, cache_read, output'
        prices = {'model': 'model-1', 'input': 1000, 'cache_write_5m': 100, 'cache_write_1h': 200, 'cache_read': 10.5,
                  'output': 5000}
        for model_prices, cost, cost_in_words in (([], {'not_measured': no_price}, f'not measured ({no_price})'),
                                                  ([prices], 4.72, '4.72')):
            self.cfg['model_prices'] = model_prices
            table = self.table(record)
            self.assertEqual(table[table.index('Model tokens') + 1:table.index('Tool calls')], [
                '  devloop-developer: input 1000, cache writes for 5 minutes 2000, cache writes for 1 hour 500, '
                'cache reads 40000, output 600', f'    estimated cost: {cost_in_words}',
                '  devloop-filter: not measured (no conversation file fits)'])
            printed = self.stats(record, '--json')
            self.assertEqual(json.loads(printed)['model_tokens'], {
                'developer': {'input': 1000, 'cache_write_5m': 2000, 'cache_write_1h': 500,
                                      'cache_read': 40000, 'output': 600, 'estimated_cost': cost},
                'filter': {'not_measured': 'no conversation file fits'}})
            self.assertNotIn(CONTENT, printed + '\n'.join(table))

    def test_the_table_and_the_json_have_the_tool_calls_of_each_role(self):
        record, folders = self.record_with_sessions(), self.cfg['conversation_folders']
        write_lines(Path(folders['claude_code'], '-a', 's1.jsonl'),
                    claude_code_tool_use('05:00.000', 'c1', command='semble search x . && semble index .'),
                    claude_code_tool_use('05:30.000', 'c2', command=f'echo "{CONTENT}"'),
                    claude_code_tool_use('05:40.000', 'c3', command='chunkhound index .'),
                    claude_code_block('05:50.000', 'user', type='tool_result', tool_use_id='c2', is_error=True))
        write_lines(Path(folders['codex'], '2026', '01', '02', 'rollout-x-s2.jsonl'),
                    codex_command('05:00.000', 'agentsview session list'))
        record['sessions'].append({**record['sessions'][0], 'role': 'reviewer', 'provider': 'codex',
                                   'session_id': 's2'})
        table, printed = self.table(record), self.stats(record, '--json')
        self.assertEqual(table[table.index('Tool calls') + 1:table.index('Settings at the start')], [
            '  devloop-developer: calls 3, failed calls 1, repeated calls 0, '
            f'{NO_TEST_RUNS}, semble executions 2, chunkhound executions 1, agentsview executions 0',
            '  devloop-filter: not measured (no conversation file fits)',
            '  devloop-reviewer: calls 1, failed calls not measured (Codex does not mark each call that failed), '
            'repeated calls not measured (Codex does not record a command that never ended), '
            f'{NO_TEST_RUNS}, semble executions 0, chunkhound executions 0, agentsview executions 1'])
        test_runs = dict.fromkeys(('full_test_runs', 'full_test_runs_without_change'),
                                  {'not_measured': 'full_test_commands in the settings is empty'})
        self.assertEqual(json.loads(printed)['tool_calls'], {
            'developer': {'calls': 3, 'failed_calls': 1, 'repeated_calls': 0, 'semble_executions': 2,
                                  'chunkhound_executions': 1, 'agentsview_executions': 0, **test_runs},
            'filter': {'not_measured': 'no conversation file fits'},
            'reviewer': {'calls': 1, 'semble_executions': 0, 'chunkhound_executions': 0,
                                 'agentsview_executions': 1, **test_runs,
                                 'failed_calls': {'not_measured': 'Codex does not mark each call that failed'},
                                 'repeated_calls': {
                                     'not_measured': 'Codex does not record a command that never ended'}}})
        self.assertNotIn(CONTENT, printed + '\n'.join(table))

    def test_the_table_and_the_json_have_the_repeated_calls_and_the_full_test_runs_of_each_role(self):
        record, folders = self.record_with_sessions(), self.cfg['conversation_folders']
        self.cfg['full_test_commands'] = ['npm test']
        ended = {'stdout': '', 'stderr': '', 'interrupted': False}
        lines = ['npm test', 'npm test', 'ls a', 'npm test', 'ls a', 'ls a', 'make a', 'npm test']
        write_lines(Path(folders['claude_code'], '-a', 's1.jsonl'), *(
            entry for number, line in enumerate(lines) for entry in (
                claude_code_tool_use(f'0{number}:10.000', f'c{number}', command=line),
                {**claude_code_block(f'0{number}:20.000', 'user', type='tool_result', tool_use_id=f'c{number}'),
                 'toolUseResult': ended})))
        write_lines(Path(folders['codex'], '2026', '01', '02', 'rollout-x-s2.jsonl'),
                    codex_command('05:00.000', 'npm test'), codex_command('05:10.000', 'npm test | tail -5'))
        record['sessions'][0]['end'] = None
        record['sessions'].append({**record['sessions'][0], 'role': 'reviewer', 'provider': 'codex',
                                   'session_id': 's2'})
        table, values = self.table(record), json.loads(self.stats(record, '--json'))['tool_calls']
        why = 'Codex does not record a command that never ended'
        for role, repeated, runs, without_change in (('developer', 3, 4, 2),
                                                     ('reviewer', None, 2, None)):
            in_table = [f'not measured ({why})' if number is None else number for number in (repeated, without_change)]
            [line] = [line for line in table if line.startswith(f'  devloop-{role}: calls ')]
            self.assertIn(f', repeated calls {in_table[0]}, full test runs {runs}, '
                          f'full test runs without change {in_table[1]}, ', line)
            in_json = [{'not_measured': why} if number is None else number for number in (repeated, without_change)]
            self.assertEqual([values[role][name] for name in (
                'repeated_calls', 'full_test_runs', 'full_test_runs_without_change')], [in_json[0], runs, in_json[1]])

    def test_a_story_that_was_closed_before_has_0_for_a_role_that_had_no_conversation_and_no_work(self):
        record = self.record_with_sessions()
        record['sessions'][1]['end'] = record['sessions'][0]['end']
        for role in ('developer', 'filter'):
            self.cfg['team'][role]['workdir'] = f'/clones/{role}'
        table = self.table(record)
        for line in ('  devloop-filter: input 0, cache writes for 5 minutes 0, cache writes for 1 hour 0, '
                     'cache reads 0, output 0', '    estimated cost: 0.00',
                     '  devloop-filter: calls 0, failed calls 0, repeated calls 0, '
                     f'{NO_TEST_RUNS}, semble executions 0, chunkhound executions 0, agentsview executions 0'):
            self.assertIn(line, table)
        record['history'] = [{**step(1, 'filter'), 'at': '2026-01-02T03:05:00Z', 'role': 'filter'}, *HISTORY]
        self.assertEqual(self.table(record).count('  devloop-filter: not measured (no conversation file fits)'), 2)

    def test_the_table_has_the_name_of_the_team_and_a_record_with_older_names_has_the_same_numbers(self):
        record = self.record_with_sessions()
        developer, reviewer = record['sessions']
        reviewer.update(role='filter-hard', end=developer['end'])           # it had no work: 0 in place of no number
        record['sessions'].append({**developer, 'session_id': 's1', 'model': 'model-2', 'effort': 'low'})
        for role in ('developer', 'filter-hard'):
            self.cfg['team'][role]['workdir'] = f'/clones/{role}'
        table, values = self.table(record), self.stats(record, '--json')
        self.assertIn('  devloop-filter-hard: input 0, cache writes for 5 minutes 0, cache writes for 1 hour 0, '
                      'cache reads 0, output 0', table)
        for names in (WITH_DEVLOOP, WITH_UNDERSCORE):
            older = json.loads(record_with_old_names(json.dumps(record), names))
            self.assertNotEqual(older, record)
            self.assertEqual((self.table(older), self.stats(older, '--json')), (table, values))
            self.assertEqual(json.loads(self.run_cli('stats', '--all', '--json')), [json.loads(values)])
        self.cfg['team']['name'] = 'acme'
        self.assertEqual(self.table(record), [line.replace('devloop-', 'acme-') for line in table])
        self.assertEqual(self.stats(record, '--json'), values)

    def test_a_start_with_other_settings_than_the_role_had_before_has_a_line(self):
        opening = ('claude_code', 'model-1', 'high')
        last_line = '  agent tools: semble, agentsview'
        line = 'Settings of devloop-conductor from 2026-01-02T03:0{}:00.000Z on: {}'
        for name, starts, expected in (
                ('the same', [opening], []),
                ('another model', [('claude_code', 'model-2', 'high')], [(1, 'claude_code, model-2, high')]),
                ('another effort', [('claude_code', 'model-1', 'low')], [(1, 'claude_code, model-1, low')]),
                ('another provider', [('codex', 'model-1', 'high')], [(1, 'codex, model-1, high')]),
                ('two changes, the second back to the opening', [('codex', 'model-3', 'low')] * 2 + [opening],
                 [(1, 'codex, model-3, low'), (3, 'claude_code, model-1, high')]),
                ('from before the model was recorded', [('codex',)], [])):
            with self.subTest(name):
                entries = [dict(zip(('provider', 'model', 'effort'), values)) for values in (opening[:1], *starts)]
                record = {**FULL_RECORD, 'sessions': [
                    {'role': 'conductor', 'session_id': {'not_recorded': 'why'}, 'end': None,
                     'start': f'2026-01-02T03:0{minute}:00.000Z', **values} for minute, values in enumerate(entries)]}
                table = self.table(record)
                self.assertEqual(table[table.index(last_line) + 1:], [line.format(*change) for change in expected])
                changes = json.loads(self.stats(record, '--json'))['settings_changes']
                self.assertEqual([f"{change['provider']}, {change['model']}, {change['effort']}" for change in changes],
                                 [values for _, values in expected])

    def test_what_the_record_lacks_of_the_opening_is_no_change(self):
        start = {'role': 'developer', 'provider': 'codex', 'session_id': {'not_recorded': 'why'}, 'end': None,
                 'start': '2026-01-02T03:01:00.000Z'}
        for settings in (FULL_RECORD['settings'], None,
                         {**FULL_RECORD['settings'], 'team': {'not_recorded': 'no record of the team'}}):
            record = {**FULL_RECORD, 'settings': settings,
                      'sessions': [start, {**start, 'model': 'model-2', 'effort': 'low'}]}
            self.assertNotIn('Settings of', '\n'.join(self.table(record)))

    def test_only_the_json_of_all_stories_has_the_model_tokens(self):
        write_record(self.cfg, self.record_with_sessions())
        [values] = json.loads(self.run_cli('stats', '--all', '--json'))
        self.assertEqual(values['model_tokens']['developer']['input'], 1000)
        with mock.patch('commands.story_commands.model_tokens.entries_in_files') as read:
            self.assertNotIn('odel tokens', self.run_cli('stats', '--all'))
        read.assert_not_called()


class FinishedStoriesTest(StoryCase):
    """Three finished Stories, of 50, 30 and 39 minutes; the one of 30 is from before the table."""

    def setUp(self):
        super().setUp()
        self.first = {**FULL_RECORD, 'merged': {'at': at(50)}}
        self.older = {'story': 'APPAI-9', 'state': 'merged', 'tasks': [team_task('APPAI-10', None, 2)],
                      'history': [entry(5, 'open'), entry(35, 'close')], 'merged': {'at': at(34)}}
        self.last = {**self.first, 'story': 'APPAI-500', 'tasks': [],
                     'history': [entry(22, 'open'), entry(59, 'close')], 'clearing': {'state': 'cleared',
                     'asked_at': at(20)},
                     'merged': {'at': at(57)}, 'settings': {**FULL_RECORD['settings'], 'team': {}}}

    def write_records(self):
        for record in (self.last, self.older, self.first):
            write_record(self.cfg, record)

    def write_what_does_not_count(self):
        for key, state in (('APPAI-1', 'tasks'), ('APPAI-2', 'pr'), ('APPAI-3', 'abandoned')):
            write_record(self.cfg, {**self.first, 'story': key, 'state': state})
        Path(record_path(self.cfg, 'APPAI-4')).write_text('{')

    def test_each_finished_story_has_a_line_and_their_times_stand_together(self):
        self.write_records()
        self.write_what_does_not_count()
        self.assertEqual(self.run_cli('stats', '--all').splitlines(), [
            'Time in minutes',
            f'{S}: total 50.0, changed lines 165, fix rounds 5; its record lacks: settings',
            'APPAI-9: total 30.0, changed lines not measured (the record is older than this value), fix rounds 2; '
            'its record lacks: team preparation, size, settings',
            'APPAI-500: total 39.0, changed lines 165, fix rounds 0',
            'total time of 3 finished Stories: median 39.0, from 30.0 to 50.0',
            f'from the first start, {at(0)}, to the last merge, {at(57)}: 57.0'])

    def test_a_story_whose_record_names_no_merge_counts_and_the_span_says_so(self):
        self.write_records()
        for key, minute, merged in (('APPAI-600', 45, {}), ('APPAI-601', 47, {'merged': {'at': None}})):
            write_record(self.cfg, {'story': key, 'state': 'merged', 'tasks': [], **merged,
                                    'history': [entry(42, 'open'), entry(minute, 'close')]})
        lines = self.run_cli('stats', '--all').splitlines()
        self.assertEqual([line.split(',')[0] for line in lines[4:6]], ['APPAI-600: total 3.0', 'APPAI-601: total 5.0'])
        self.assertEqual(lines[6:], [
            'total time of 5 finished Stories: median 30.0, from 3.0 to 50.0',
            f'from the first start, {at(0)}, to the last merge, {at(57)}: 57.0 (2 of the Stories name no merge)'])
        for record in (self.first, self.older, self.last):
            write_record(self.cfg, {**record, 'merged': None})
        self.assertEqual(self.run_cli('stats', '--all').splitlines()[-1],
                         'from the first start to the last merge: not measured (no record names its merge)')

    def test_json_is_a_list_of_what_each_story_gives_alone(self):
        self.write_records()
        self.write_what_does_not_count()
        self.assertEqual(json.loads(self.run_cli('stats', '--all', '--json')), [
            json.loads(self.run_cli('stats', '--story', key, '--json')) for key in (S, 'APPAI-9', 'APPAI-500')])

    def test_without_a_finished_story_it_says_so(self):
        self.write_what_does_not_count()
        self.assertEqual(self.run_cli('stats', '--all'), 'NO_FINISHED_STORIES\n')
        self.assertEqual(json.loads(self.run_cli('stats', '--all', '--json')), [])

    def test_either_one_story_or_all_of_them(self):
        self.run_cli('stats', code=2)
        self.run_cli('stats', '--all', '--story', S, code=2)


if __name__ == '__main__':
    unittest.main()
