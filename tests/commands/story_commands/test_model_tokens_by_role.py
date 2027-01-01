"""The sums of a role over its sessions, and what they cost. The counts of the sessions are given."""
import unittest
from unittest import mock

from commands.story_commands.model_tokens import ModelTokens
from commands.story_commands.model_tokens_by_role import model_tokens_by_role
from shared.story.records import not_recorded

PRICE_A = {'model': 'a', 'input': 1, 'cache_write_5m': 20, 'cache_write_1h': 300, 'cache_read': 0.5, 'output': 4000}
PRICE_B = {'model': 'b', 'input': 7, 'cache_write_5m': 0, 'cache_write_1h': 0, 'cache_read': 0, 'output': 0}
MILLION = 1_000_000


class ModelTokensByRoleTest(unittest.TestCase):
    def add_up(self, *counts, prices=()):
        """`counts` are (role, what the count of one of its sessions gives or raises)."""
        with mock.patch('commands.story_commands.model_tokens_by_role.count_model_tokens',
                        side_effect=[count for _, count in counts]):
            return model_tokens_by_role({'model_prices': list(prices)},
                                        {'sessions': [{'role': role, 'session_id': 's'} for role, _ in counts]})

    def test_the_sessions_and_the_models_of_a_role_are_added_up_each_with_its_own_price(self):
        found = self.add_up(('x', {'a': ModelTokens(MILLION, 2 * MILLION, 3 * MILLION, 4 * MILLION, 5 * MILLION)}),
                            ('y', {'b': ModelTokens(MILLION, 0, 0, 0, 0)}),
                            ('x', {'a': ModelTokens(MILLION, 0, 0, 0, 0), 'b': ModelTokens(2 * MILLION, 0, 0, 0, 1)}),
                            prices=(PRICE_A, PRICE_B))
        self.assertEqual(found, {
            'x': {'input': 4 * MILLION, 'cache_write_5m': 2 * MILLION, 'cache_write_1h': 3 * MILLION,
                  'cache_read': 4 * MILLION, 'output': 5 * MILLION + 1,
                  'estimated_cost': 2 + 40 + 900 + 2 + 20000 + 14},
            'y': {'input': MILLION, 'cache_write_5m': 0, 'cache_write_1h': 0, 'cache_read': 0, 'output': 0,
                  'estimated_cost': 7}})

    def test_without_a_price_of_a_model_that_was_used_there_is_no_cost(self):
        no_output = {kind: price for kind, price in PRICE_A.items() if kind != 'output'}
        used = {'a': ModelTokens(1, 0, 0, 0, 0), 'b': ModelTokens(1, 0, 0, 0, 0), 'c': ModelTokens(0, 0, 0, 0, 0)}
        found = self.add_up(('x', used), prices=[no_output])
        self.assertEqual(found['x']['estimated_cost'], not_recorded(
            'no price in the settings for a: output; b: input, cache_write_5m, cache_write_1h, cache_read, output'))
        self.assertEqual(self.add_up(('x', used), prices=[PRICE_A, PRICE_B])['x']['estimated_cost'], 8 / MILLION)

    def test_wrong_prices_give_no_cost(self):
        for wrong in ('text', {**PRICE_A, 'input': '1'}, {'input': 1}):
            cost = self.add_up(('x', {'a': ModelTokens(1, 0, 0, 0, 0)}), prices=[wrong])['x']['estimated_cost']
            self.assertEqual(cost, not_recorded(
                'model_prices in the settings is wrong: `bin/devloop workplace check` says where'))

    def test_a_role_is_not_measured_when_one_of_its_sessions_is_not(self):
        measured, not_found = {'a': ModelTokens(1, 0, 0, 0, 0)}, not_recorded('no conversation file fits')
        found = self.add_up(('x', measured), ('x', not_found), ('y', OSError('/a/path')), ('y', measured),
                            ('z', measured), prices=[PRICE_A])
        self.assertEqual((found['x'], found['y'], found['z']['input']), (
            not_found, not_recorded('a conversation file could not be read: OSError'), 1))

    def test_a_session_in_which_the_role_used_nothing_counts_as_0_and_costs_nothing(self):
        sessions = [{'role': role, 'session_id': session_id}
                    for role, session_id in (('x', 'unused'), ('x', 's1'), ('y', 'unused'))]
        with mock.patch('commands.story_commands.model_tokens_by_role.count_model_tokens',
                        return_value={'b': ModelTokens(MILLION, 0, 0, 0, 2)}), \
                mock.patch('commands.story_commands.model_tokens_by_role.used_nothing',
                           lambda cfg, data, session: session['session_id'] == 'unused'):
            found = model_tokens_by_role({'model_prices': [PRICE_B]}, {'sessions': sessions})
        self.assertEqual(found, {
            'x': {'input': MILLION, 'cache_write_5m': 0, 'cache_write_1h': 0, 'cache_read': 0, 'output': 2,
                  'estimated_cost': 7},
            'y': dict.fromkeys((*ModelTokens._fields, 'estimated_cost'), 0)})


if __name__ == '__main__':
    unittest.main()
