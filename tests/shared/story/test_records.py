"""The text of a Story's record: other versions of the kit read the same file, and so does a person."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shared.story.records import add_to_history, record_path, write_record

WRITTEN = """{
  "summary": "로그인 화면",
  "story": "APPAI-456",
  "pr": null,
  "history": [
    {
      "at": "2026-12-29T00:00:00Z",
      "event": "resume",
      "note": "다시"
    }
  ],
  "updated_at": "2026-12-29T00:00:00Z"
}"""


class RecordsTest(unittest.TestCase):
    def test_a_record_is_written_letter_by_letter_as_before(self):
        data = {'summary': '로그인 화면', 'story': 'APPAI-456', 'pr': None}
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch('shared.story.records.time_text', return_value='2026-12-29T00:00:00Z'):
            add_to_history(data, 'resume', note='다시')
            write_record({'state_dir': folder}, data)
            self.assertEqual(Path(record_path({'state_dir': folder}, 'APPAI-456')).read_text(encoding='utf-8'), WRITTEN)
