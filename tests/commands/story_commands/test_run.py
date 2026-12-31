"""What every command of devloop story that changes a record does before its own function."""
import threading
import unittest

from shared.story.kept_turn_off import keep_turn_off, read_kept_turn_off
from shared.story.records import RecordInUse, auto_merge_locked, records_locked, write_auto_merge
from tests.helpers.story import S, StoryCase, sha


class KeptTurnOffTest(StoryCase):
    def setUp(self):
        super().setUp()
        self.to_pull_request()
        self.to_gate()
        write_auto_merge(self.cfg, S, sha(20))

    def keep(self):
        keep_turn_off(self.cfg, S, sha(20), 'HOLD conflict')

    def test_the_next_command_takes_it_over_before_anything_else(self):
        self.keep()
        self.assertTrue(self.next().startswith('ARMED'))          # it takes no lock and writes nothing
        turn_off = read_kept_turn_off(self.cfg, S)
        self.assertIn('REFUSED stop', self.st('close', '--result', 'abandoned', code=1))   # not: auto-merge is on
        record = self.record()
        self.assertEqual((record['turned_off'], 'armed' in record), (turn_off, False))
        self.assertIsNone(read_kept_turn_off(self.cfg, S))
        self.assertEqual(self.next(), f'GATE pr=7 head={sha(20)} turned_off=HOLD conflict')

    def test_a_command_that_saves_its_record_does_not_lose_it(self):
        def meanwhile():
            self.server.meanwhile = lambda: None
            with auto_merge_locked(self.cfg, 0):                  # the command has it only for the taking over
                self.keep()
            seen.append(self.record())
        seen, self.server.meanwhile = [], meanwhile
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
        self.assertNotEqual(self.record(), seen[0])               # written again after that
        self.assertIn('armed', self.record())
        self.assertIsNotNone(read_kept_turn_off(self.cfg, S))
        self.st('ack', '--note', 'n')
        self.assertEqual((self.record()['turned_off']['why'], 'armed' in self.record()), ('HOLD conflict', False))

    def test_a_command_waits_for_who_changes_auto_merge(self):
        with auto_merge_locked(self.cfg):
            command = threading.Thread(target=self.st, args=('ack', '--note', 'n'))
            command.start()
            command.join(0.5)
            self.assertTrue(command.is_alive())
            with self.assertRaises(RecordInUse), records_locked(self.cfg, 0):     # it has that lock already
                pass
            self.keep()
        command.join()
        self.assertEqual([entry['event'] for entry in self.record()['history'][-2:]], ['disarmed', 'ack'])


if __name__ == '__main__':
    unittest.main()
