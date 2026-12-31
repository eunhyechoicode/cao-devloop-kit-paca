import unittest
from datetime import datetime, timezone

from shared.clock import time_text, time_text_with_milliseconds


class TimeTextTest(unittest.TestCase):
    def test_the_form_of_the_records(self):
        self.assertEqual(time_text(datetime(2026, 1, 2, 3, 4, 5, 678901, timezone.utc)), '2026-01-02T03:04:05Z')

    def test_the_form_of_the_conversation_files_is_cut_and_not_rounded(self):
        self.assertEqual(time_text_with_milliseconds(datetime(2026, 1, 2, 3, 4, 5, 678999, timezone.utc)),
                         '2026-01-02T03:04:05.678Z')


if __name__ == '__main__':
    unittest.main()
