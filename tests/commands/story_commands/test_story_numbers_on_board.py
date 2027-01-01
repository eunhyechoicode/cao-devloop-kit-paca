"""The numbers of a merged Story in its custom fields on the board, when the Story is closed."""
import json
import unittest
from pathlib import Path
from unittest import mock

from commands.story_commands.story_numbers_on_board import add_up_roles, numbers_of_story, write_story_numbers
from commands.story_commands.story_table import story_values
from shared.paca.api import Paca
from shared.paca.story_numbers import StoryNumber
from shared.story.records import not_recorded, write_record
from shared.team.roles import TeamRole
from tests.helpers.conversations import claude_code_entry, claude_code_tool_use, write_lines
from tests.helpers.story import S, StoryCase

FIELD_KEYS = {number: f'field_{place}' for place, number in enumerate(StoryNumber)}
NOT_SHOWN = f'NOT_SHOWN paca.custom_fields of {S} on the board: '
CLOSED = f'CLOSED {S} merged'


class StoryNumbersOnBoardTest(StoryCase):
    def setUp(self):
        """A merged Story that only has to be closed, in a project with a number field for each number."""
        super().setUp()
        self.server.lists['/custom-fields'] += [
            {'field_key': key, 'display_name': key, 'field_type': 'number'} for key in FIELD_KEYS.values()]
        self.to_pull_request()
        self.to_done()
        self.server.writes.clear()

    def name_fields(self, **fields):
        self.cfg['paca']['custom_fields'].update(fields)

    def measure_everything(self):
        """Each number is another one, and the cost of each role has more than two decimals."""
        record = self.record()
        record['history'][0]['at'] = '2026-12-01T00:00:00Z'
        failed = {'at': record['history'][-1]['at'], 'event': 'pr-result', 'verdict': 'FAIL', 'head': 'c'}
        record['history'] += [{**failed, 'stage': stage} for stage in ('verify', 'verify', 'final', 'final', 'final')]
        record['tasks'][0]['rounds'] = 4
        for place, session in enumerate(record['sessions'], 1):
            session.update(session_id=f's{place}', provider='claude_code', start='2026-01-02T03:00:00.000Z')
            write_lines(Path(self.cfg['conversation_folders']['claude_code'], '-a', f's{place}.jsonl'),
                        claude_code_entry('05:00.000', 'm1', 'model-1', (1004, 0, 0, 0)),
                        *(claude_code_tool_use('05:00.000', f'c{call}', 'Read') for call in range(place * 10)))
        self.cfg['model_prices'] = [{'model': 'model-1', 'input': 1000, 'cache_write_5m': 1, 'cache_write_1h': 1,
                                     'cache_read': 1, 'output': 1}]
        write_record(self.cfg, record)

    def close(self):
        return self.st('close', '--result', 'merged').splitlines()

    def in_fields(self):
        return self.item(S)['custom_fields']

    def test_the_six_numbers_are_those_of_stats_and_all_else_of_the_task_stays(self):
        self.name_fields(**FIELD_KEYS)
        self.measure_everything()
        self.item(S)['custom_fields'] = {'result': 'by a person', FIELD_KEYS['fix_rounds']: 99}
        before = dict(self.item(S))
        self.assertEqual(self.close(), [CLOSED])
        stats, table = json.loads(self.st('stats', '--json')), self.st('stats')
        cost = sum(role['estimated_cost'] for role in stats['model_tokens'].values())
        self.assertEqual((f'{cost:.3f}', stats['counts']['fix_rounds']), ('7.028', 4))
        minutes = f"{stats['total_seconds'] / 60:.1f}"
        self.assertIn(f'  total: {minutes}\n', table)
        numbers = {'total_minutes': float(minutes), 'estimated_cost': 7.03, 'fix_rounds': 4, 'failed_final_reviews': 3,
                   'failed_verifies': 2, 'developer_tool_calls': 50}
        written = {FIELD_KEYS[number]: value for number, value in numbers.items()}
        write_story_numbers(self.cfg, self.record(), story_values(self.cfg, self.record()))      # a second write
        self.assertEqual([body for _, _, body, _ in self.sent()][1:], [{'custom_fields': written}] * 2)
        now = self.item(S)
        self.assertEqual(now, {**before, 'version': now['version'],
                               'custom_fields': {'result': 'by a person', **written}})

    def test_the_first_story_of_the_trial_has_its_cost_and_the_tool_calls_of_its_developers(self):
        """The hard lane had no work. The developer and the reviewer were started anew before theirs, so that their
        first entry ended without a conversation."""
        self.name_fields(estimated_cost=FIELD_KEYS['estimated_cost'],
                         developer_tool_calls=FIELD_KEYS['developer_tool_calls'])
        self.measure_everything()
        record, no_file = self.record(), not_recorded('no conversation file fits')
        for session in list(record['sessions']):
            self.cfg['team'][session['role']]['workdir'] = f"{self.tmp.name}/{session['role']}"
            if session['role'] in (TeamRole.DEVELOPER_HARD, TeamRole.FILTER_HARD):
                session['session_id'] = no_file
            if session['role'] in (TeamRole.DEVELOPER, TeamRole.REVIEWER):
                record['sessions'].insert(0, {**session, 'session_id': no_file, 'start': '2026-01-02T02:00:00.000Z',
                                              'end': session['start']})
        write_record(self.cfg, record)
        self.assertEqual(self.close(), [CLOSED])
        self.assertEqual(self.in_fields(), {FIELD_KEYS['estimated_cost']: 5.02,         # five roles, 1.004 each
                                            FIELD_KEYS['developer_tool_calls']: 20})
        stats = json.loads(self.st('stats', '--json'))
        self.assertEqual([(stats['tool_calls'][role]['calls'], stats['model_tokens'][role]['input'])
                          for role in TeamRole],
                         [(10, 1004), (20, 1004), (0, 0), (40, 1004), (50, 1004), (60, 1004), (0, 0)])

    def test_what_cannot_be_written_is_named_once_with_the_reason_and_the_rest_is_written(self):
        self.name_fields(total_minutes='gone', estimated_cost=FIELD_KEYS['estimated_cost'], fix_rounds='cost',
                         failed_final_reviews='risk', failed_verifies='field_5', developer_tool_calls='field_5')
        self.assertEqual(self.close(), [
            f'{NOT_SHOWN}total_minutes: the project has no custom field with this key; '
            f'estimated_cost: not measured ({TeamRole.CONDUCTOR}: no conversation file fits); '
            'failed_final_reviews: the custom field with this key is no number field; '
            'failed_verifies, developer_tool_calls: another number names the same field (no command tries again)',
            CLOSED])
        self.assertEqual(self.in_fields(), {'cost': 0})

    def test_minutes_have_one_decimal_and_one_role_that_is_not_measured_leaves_no_sum(self):
        no_price, no_file = {'not_measured': 'no price'}, {'not_measured': 'no file'}
        counts = {'fix_rounds': 0, 'failed_final_reviews': 0, 'failed_verifies': 0}
        values = {'total_seconds': 100, 'counts': counts,
                  'model_tokens': {'a': {'estimated_cost': 1.5}, 'b': {'estimated_cost': no_price}},
                  'tool_calls': {'devloop-developer': {'calls': 3}, 'devloop-developer-hard': no_file}}
        numbers = numbers_of_story(values)
        self.assertEqual(numbers['total_minutes'], 1.7)
        self.assertEqual((numbers['estimated_cost'], numbers['developer_tool_calls']), (
            {'not_measured': 'b: no price'}, {'not_measured': 'devloop-developer-hard: no file'}))
        values.update(model_tokens=no_file, tool_calls={
            'devloop-developer': {'calls': 3}, 'devloop-developer-hard': {'calls': 4}, 'devloop-filter': no_file})
        numbers = numbers_of_story(values)
        self.assertEqual((numbers['estimated_cost'], numbers['developer_tool_calls']), (no_file, 7))

    def test_the_cost_is_rounded_once_and_without_the_float_errors_of_its_steps(self):
        costs = [0.045] * 6 + [0.105]       # 0.375, but 0.37499999999999994 when they are added one after the other
        by_role = {role: {'estimated_cost': cost} for role, cost in zip(TeamRole, costs, strict=True)}
        self.assertEqual(add_up_roles(by_role, 'estimated_cost', by_role), 0.38)

    def test_when_paca_refuses_or_does_not_answer_the_story_is_closed_all_the_same(self):
        for method in ('fields', 'set_custom_fields'):
            for status in (403, 500, 0):
                with self.subTest(method, status=status):
                    self.setUp()
                    self.name_fields(fix_rounds='cost', failed_verifies='field_4', total_minutes='gone')
                    real = getattr(Paca, method)

                    def failing(*args):
                        self.server.instead = status, b'{\n "error": "no\r\nright"\n}' if status else b''
                        return real(*args)
                    with mock.patch.object(Paca, method, failing):
                        not_shown, closed = self.close()
                    named = 'total_minutes, fix_rounds' if method == 'fields' else 'fix_rounds'
                    self.assertIn(f'{named}, failed_verifies: missing or not confirmed: paca ', not_shown)
                    self.assertEqual((not_shown.count(f'paca {status}: '), closed), (1, CLOSED))
                    record = self.record()
                    self.assertEqual((record['state'], record['table_on_board'], self.in_fields()), (
                        'merged', {'comment': self.server.activities[456][0]['id']}, {}))

    def test_a_command_that_is_cut_off_at_the_numbers_has_the_comment_of_the_table_in_the_record(self):
        self.name_fields(fix_rounds='cost')
        with mock.patch.object(Paca, 'fields', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.close()
        self.assertEqual(self.record()['table_on_board'], {'comment': self.server.activities[456][0]['id']})

    def test_only_a_named_field_leads_to_requests(self):
        requests = []
        for fields in ({}, {'fix_rounds': 'cost'}, {'fix_rounds': 'gone'}):
            self.setUp()
            self.server.lists['/custom-fields'] = [
                {'field_key': 'cost', 'display_name': 'cost', 'field_type': 'number'}]      # one page
            self.name_fields(**fields)
            self.server.seen.clear()
            self.close()
            requests.append(([path for path, _ in self.server.seen], [method for method, *_ in self.sent()]))
        reads, writes = requests[0]
        self.assertNotIn('/custom-fields', reads)
        self.assertEqual(writes, ['POST'])
        self.assertEqual(requests[1:], [([*reads, '/custom-fields'], ['POST', 'PATCH']),
                                        ([*reads, '/custom-fields'], ['POST'])])


if __name__ == '__main__':
    unittest.main()
