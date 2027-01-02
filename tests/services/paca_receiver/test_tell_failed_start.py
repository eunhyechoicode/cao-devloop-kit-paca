"""services/paca_receiver/tell_failed_start.py: the words of the comment for each end of a start, and the alert when
Paca does not take that comment."""
import os
import unittest
from unittest import mock

from services.paca_receiver.start_by_comment import EndedStart
from services.paca_receiver.start_draft import refused
from services.paca_receiver.tell_failed_start import tell_failed_start
from shared.leaks import scan_text
from shared.store import Store
from tests.helpers.paca import uid
from tests.helpers.receiver import DraftCase

COMMENT = uid(525)
UNKNOWN = {'result': 'unknown', 'http': 500}
RAW = 'what Paca says of the error'


class TellFailedStartTest(DraftCase):
    def setUp(self):
        super().setUp()
        self.cfg['state_dir'] = os.path.join(self.dir, 'state')
        self.store = Store(self.cfg, 'devloop-paca-receiver')

    def tell(self, answer, task_name='DEV-20', taken=True):
        """Returns the texts of the comments that are on the draft after that, and the alerts as (title, body)."""
        self.server.activities[20] = []
        with mock.patch('services.paca_receiver.tell_failed_start.notify_user', return_value=taken) as notify:
            tell_failed_start(self.cfg, self.store, COMMENT, EndedStart(uid(120), task_name, answer))
        return ([activity['content']['text'] for activity in self.server.activities[20]],
                [call.args[2:] for call in notify.mock_calls])

    def test_each_end_is_told_by_one_comment_about_the_comment(self):
        not_started = (f'The comment {COMMENT} did not start it: the check %s. That comment starts nothing any more. '
                       'To try again, write a new one.')
        for answer, words in (
                (refused('form'), not_started % '"form" failed'),
                (refused('changed', 412), not_started % '"changed" failed (Paca\'s status 412)'),
                (refused('changed', 0), not_started % '"changed" failed'),      # Paca did answer
                (refused('paca', 503), not_started % '"paca" failed (Paca\'s status 503)'),
                (refused('paca', 0), not_started % '"paca" failed (Paca\'s status 0, no usable answer)'),
                (UNKNOWN, f"It is not known whether the comment {COMMENT} started it (Paca's status 500). Look at the "
                          'Story.')):
            self.assertEqual(self.tell(answer), ([words], []))

    def test_a_comment_that_cannot_be_written_leads_to_an_alert_with_both_statuses(self):
        start, comment = "failed (Paca's status {})", "The comment that should say so there failed (Paca's status {})"
        for answer, name, comment_status, title, words in (
                (refused('paca', 403), 'DEV-20', 403, 'a comment did not start DEV-20', start.format(403)),
                (refused('form'), 'DEV-20', 403, 'a comment did not start DEV-20', 'the check "form" failed. '),
                (refused('changed', 412), 'DEV-20', 403, 'a comment did not start DEV-20', start.format(412)),
                (refused('paca', 403), uid(120), 503, f'a comment did not start {uid(120)}', start.format(403)),
                (UNKNOWN, 'DEV-20', 502, 'not known whether a comment started DEV-20',
                 f"whether the comment {COMMENT} started it (Paca's status 500). Look at the Story. The comment")):
            self.server.instead = None
            self.answer_writes_with(comment_status, {'success': False, 'error': RAW})
            told, ((found_title, body),) = self.tell(answer, name)
            self.assertEqual((told, found_title), ([], f'[devloop] {title}'))
            self.assertTrue(body.startswith(f'{name}: '), body)
            for part in (words, comment.format(comment_status)):
                self.assertIn(part, body)
            for part in ("the conductor's role in Paca may not write there", '`bin/devloop check`',
                         '`setup/paca_policies/README.md`'):
                self.assertEqual(part in body, 403 in (answer.get('http'), comment_status), body)
            self.assertNotIn(RAW, body)
            self.assertEqual(scan_text(f'{found_title}\n{body}'), [])

    def test_an_alert_that_no_channel_takes_is_in_the_log_and_not_sent_again(self):
        self.answer_writes_with(403, {'success': False, 'error': RAW})
        self.assertEqual(len(self.tell(refused('form'), taken=False)[1]), 1)
        with open(self.store.path('log.md')) as fh:
            self.assertIn(f'no channel took the alert about the comment {COMMENT}, and it is not sent again', fh.read())


if __name__ == '__main__':
    unittest.main()
