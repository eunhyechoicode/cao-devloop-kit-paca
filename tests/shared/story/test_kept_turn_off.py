"""Auto-merge that was turned off without the lock on the records, beside the record and then in it."""
import copy
import tempfile
import unittest
from unittest import mock

from shared.story.kept_turn_off import (keep_turn_off, put_turn_off_into, read_kept_turn_off,
                                        take_over_kept_turn_off)
from shared.story.records import read_record, records, write_record

TURNED_OFF_AT, TAKEN_OVER_AT = '2026-12-29T00:00:00Z', '2026-12-29T00:07:00Z'
WHY = 'HOLD check_failed:test'
KEPT = {'head': 'aa', 'at': TURNED_OFF_AT, 'why': WHY}


class KeptTurnOffTest(unittest.TestCase):
    def setUp(self):
        self.cfg = {'state_dir': self.enterContext(tempfile.TemporaryDirectory())}
        self.enterContext(mock.patch('shared.story.records.time_text', return_value=TAKEN_OVER_AT))

    def write(self, **fields):
        data = {'story': 'K-1', 'pr_head': 'aa', 'history': [], **fields}
        write_record(self.cfg, data)
        return data

    def keep(self, head='aa'):
        with mock.patch('shared.story.kept_turn_off.now', return_value=TURNED_OFF_AT):
            keep_turn_off(self.cfg, 'K-1', head, WHY)

    def take_over(self):
        """The record after it. Whatever was kept is gone then."""
        take_over_kept_turn_off(self.cfg, 'K-1')
        self.assertIsNone(read_kept_turn_off(self.cfg, 'K-1'))
        return read_record(self.cfg, 'K-1')

    def test_it_is_kept_for_its_story_and_beside_the_records(self):
        before = self.write(armed={'head': 'aa'})
        self.assertIsNone(read_kept_turn_off(self.cfg, 'K-1'))
        self.keep()
        self.assertEqual(read_kept_turn_off(self.cfg, 'K-1'), KEPT)
        self.assertIsNone(read_kept_turn_off(self.cfg, 'K-2'))
        self.assertEqual(records(self.cfg), {'K-1': before})

    def test_a_write_that_fails_keeps_no_part_of_it(self):
        with mock.patch('os.replace', side_effect=OSError), self.assertRaises(OSError):
            self.keep()
        self.assertIsNone(read_kept_turn_off(self.cfg, 'K-1'))

    def test_the_record_then_says_since_when_it_is_off_and_why(self):
        self.write(armed={'head': 'aa'})
        self.keep()
        self.assertEqual(self.take_over(), {
            'story': 'K-1', 'pr_head': 'aa', 'turned_off': KEPT, 'updated_at': TAKEN_OVER_AT,
            'history': [{'at': TAKEN_OVER_AT, 'event': 'disarmed', 'head': None}]})

    def test_it_is_dropped_when_the_record_does_not_have_its_head_as_armed(self):
        for fields in ({'armed': {'head': 'bb'}}, {'armed': None}, {'auto_merge_off': {'head': 'aa'}},
                       {'turned_off': dict(KEPT, why='HOLD conflict')}):
            with self.subTest(fields):
                before = self.write(**fields)
                self.keep()
                self.assertEqual(self.take_over(), before)

    def test_a_stop_between_the_record_and_the_removal_does_no_harm(self):
        self.write(armed={'head': 'aa'})
        self.keep()
        with mock.patch('shared.story.kept_turn_off.os.remove', side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            take_over_kept_turn_off(self.cfg, 'K-1')
        between = read_record(self.cfg, 'K-1')
        self.assertEqual((between['turned_off'], read_kept_turn_off(self.cfg, 'K-1')), (KEPT, KEPT))
        self.assertEqual(self.take_over(), between)

    def test_into_a_record_that_is_only_read_nothing_is_written(self):
        before = self.write(armed={'head': 'aa'})
        self.keep()
        data = copy.deepcopy(before)
        self.assertTrue(put_turn_off_into(data, read_kept_turn_off(self.cfg, 'K-1')))
        self.assertEqual((data['turned_off'], 'armed' in data), (KEPT, False))
        self.assertEqual((read_record(self.cfg, 'K-1'), read_kept_turn_off(self.cfg, 'K-1')), (before, KEPT))
        self.assertFalse(put_turn_off_into(data, None))


if __name__ == '__main__':
    unittest.main()
