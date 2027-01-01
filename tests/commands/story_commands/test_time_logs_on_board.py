"""How long each step of a merged Story took and by which role, as time logs on the board when the Story is closed."""
import json
import unittest
from datetime import datetime, timedelta
from unittest import mock

from shared.paca.api import Paca
from shared.story.records import write_record
from tests.helpers.paca import DANA, TIME_LOGGING, uid
from tests.helpers.story import S, StoryCase, sha

NOT_SHOWN = f'NOT_SHOWN time logs of {S} on the board: '
CLOSED = f'CLOSED {S} merged'
WRITING, REVIEW = 'devloop-developer: writing', 'devloop-reviewer: review'
VERIFY = 'devloop-reviewer-hard: build and test of the pull request'


class TimeLogsOnBoardTest(StoryCase):
    def setUp(self):
        """The clock stands still, but for after()."""
        super().setUp()
        self.cfg['paca']['time_logging'] = True
        self.time = datetime(2026, 12, 24, 10)
        patched = mock.patch('shared.story.records.now', lambda: self.time.strftime('%Y-%m-%dT%H:%M:%SZ'))
        patched.start()
        self.addCleanup(patched.stop)

    def after(self, seconds, command, *args):
        self.time += timedelta(seconds=seconds)
        return self.st(command, *args)

    def step(self, seconds, status, *args, task='APPAI-457'):
        """This many seconds after the last command."""
        return self.after(seconds, 'task', '--task', task, '--status', status, *args)

    def verdict(self, seconds, stage, verdict, n, task='APPAI-457'):
        self.after(seconds, 'review', '--task', task, '--stage', stage, '--verdict', verdict, '--head', sha(n),
                   '--report', 'r')

    def plan(self, *keys):
        self.open()
        for key in keys:
            self.add(key)
        self.st('sync')
        self.st('planned')

    def write_and_review(self, writing, review):
        """Both of these many seconds; the filter takes none."""
        self.plan('APPAI-457')
        self.step(0, 'implementing', '--lane', 'normal')
        self.step(writing, 'review', '--base', sha(1), '--head', sha(2))
        self.verdict(review, 'review', 'PASS', 2)
        self.step(0, 'filter')
        self.verdict(0, 'filter', 'PASS', 2)
        self.step(0, 'done')

    def merge(self, verify=0, final=0):
        """From the last task to the Story that only has to be closed."""
        self.st('sync')
        self.st('pr', '--number', '7', '--head', sha(20))
        self.st('verify', '--head', sha(20))
        self.time += timedelta(seconds=verify)
        self.result('verify', 'PASS', sha(20))
        self.time += timedelta(seconds=final)
        self.result('final', 'PASS', sha(20))
        self.merged = True
        self.st('merged')
        self.report()
        self.server.writes.clear()

    def close(self, code=0):
        return self.st('close', '--result', 'merged', code=code).splitlines()

    def sent_time_logs(self):
        """{note: minutes} of the requests, each of which is another one, for the Story and with one date."""
        sent = [(path, body) for _, path, body, _ in self.server.writes if 'minutes_spent' in body]
        self.assertEqual({path for path, _ in sent} - {f'{TIME_LOGGING}/tasks/{uid(556)}/time-logs'}, set())
        minutes = {body['note']: body['minutes_spent'] for _, body in sent}
        self.assertEqual(len(minutes), len(sent))
        return minutes

    def assert_nothing_is_sent_again(self):
        self.server.writes.clear()
        self.assertIn(f'REFUSED {S} is closed', self.close(code=1)[0])
        self.st('ack', '--note', 'n')
        self.assertEqual(self.server.writes, [])

    def test_each_step_and_role_gets_one_time_log_with_its_whole_minutes_of_all_tasks(self):
        """A task whose later reviews go to the hard lane, one of the hard lane, and one dropped in its review."""
        self.plan('APPAI-457', 'APPAI-458', 'APPAI-459')
        self.step(500, 'implementing', '--lane', 'normal')
        n = 1
        for fixes in range(3):          # 2 is limits.hard_lane_after_fixes
            n += 1
            self.step(600 if not fixes else 200, 'review', '--base', sha(1), '--head', sha(n))
            self.verdict(40, 'review', 'FAIL', n)
            self.step(25, 'filter')     # the step has 65 s, not the 40 s until its verdict
            self.verdict(130, 'filter', 'PASS' if fixes == 2 else 'FAIL', n)
            self.step(0, 'done' if fixes == 2 else 'fixing')
        self.step(700, 'implementing', '--lane', 'hard', task='APPAI-458')
        self.step(300, 'review', '--base', sha(4), '--head', sha(5), task='APPAI-458')
        self.verdict(30, 'review', 'PASS', 5, task='APPAI-458')
        self.step(0, 'filter', task='APPAI-458')
        self.verdict(20, 'filter', 'PASS', 5, task='APPAI-458')
        self.step(0, 'done', task='APPAI-458')
        self.step(0, 'implementing', '--lane', 'normal', task='APPAI-459')
        self.after(60, 'block', '--reason', 'DEPENDENCY', '--note', 'n')
        self.after(900, 'resume', '--note', 'n')
        self.step(59, 'review', '--base', sha(5), '--head', sha(6), task='APPAI-459')
        self.take_out('APPAI-459')
        self.after(110, 'drop-task', '--task', 'APPAI-459', '--note', 'n')
        self.time += timedelta(seconds=800)
        self.merge(verify=240, final=419)
        self.time += timedelta(seconds=1000)
        self.assertEqual(self.close(), [CLOSED])
        self.assertEqual(self.sent_time_logs(), {
            WRITING: (600 + 60 + 59) // 60, 'devloop-developer: fixing': 400 // 60, REVIEW: (65 + 65 + 110) // 60,
            'devloop-filter: filter': 260 // 60, 'devloop-developer-hard: writing': 5,
            'devloop-reviewer-hard: review': (65 + 30) // 60, 'devloop-filter-hard: filter': 150 // 60, VERIFY: 4,
            'devloop-conductor: final review': 6})
        self.assertEqual(self.record()['time_logs_on_board'], {'confirmed': list(self.sent_time_logs())})
        self.assert_nothing_is_sent_again()

    def test_a_note_begins_with_the_name_of_the_team(self):
        self.cfg['team']['name'] = 'acme'
        self.write_and_review(120, 180)
        self.merge()
        self.assertEqual(self.close(), [CLOSED])
        self.assertEqual(self.sent_time_logs(), {'acme-developer: writing': 2, 'acme-reviewer: review': 3})

    def test_the_record_keeps_the_role_that_the_command_prints(self):
        self.plan('APPAI-457')
        printed = [self.step(0, 'implementing', '--lane', 'hard'),
                   self.step(0, 'review', '--base', sha(1), '--head', sha(2)), self.step(0, 'fixing')]
        self.verdict(0, 'review', 'PASS', 2)
        printed.append(self.step(0, 'filter'))
        self.verdict(0, 'filter', 'PASS', 2)
        self.step(0, 'done')
        *steps, done = [entry for entry in self.record()['history'] if entry['event'] == 'task']
        self.assertEqual([entry['role'] for entry in steps], [line.split(' to=')[1].strip() for line in printed])
        self.assertEqual({entry['role'] for entry in steps}, {
            f'{job}-hard' for job in ('developer', 'reviewer', 'filter')})
        self.assertNotIn('role', done)

    def test_a_task_that_a_person_takes_counts_up_to_then(self):
        self.write_and_review(0, 0)
        self.add('APPAI-458')
        self.st('sync')
        self.step(0, 'implementing', '--lane', 'normal', task='APPAI-458')
        self.step(0, 'review', '--base', sha(2), '--head', sha(3), task='APPAI-458')
        self.time += timedelta(seconds=90)
        self.give('APPAI-458', DANA)
        self.st('sync', code=10)
        self.after(40, 'block', '--reason', 'HUMAN_DECISION', '--note', 'n')
        self.after(600, 'resume', '--note', 'n', '--keep', 'APPAI-458', 'chat')
        self.move('APPAI-458', 'Done')
        self.after(600, 'sync')
        self.merge()
        self.assertEqual(self.close(), [CLOSED])
        self.assertEqual(self.sent_time_logs(), {REVIEW: 130 // 60})        # there is no verdict

    def test_seconds_are_added_up_before_they_become_minutes_and_never_over_two_roles(self):
        self.plan('APPAI-457', 'APPAI-458')
        for key, lane, n in (('APPAI-457', 'normal', 2), ('APPAI-458', 'hard', 3)):
            self.step(0, 'implementing', '--lane', lane, task=key)
            self.step(30, 'review', '--base', sha(1), '--head', sha(n), task=key)
            self.verdict(0, 'review', 'PASS', n, task=key)
            self.step(0, 'filter', task=key)
            self.verdict(0, 'filter', 'PASS', n, task=key)
            self.step(0, 'done', task=key)
        self.merge()
        self.assertEqual((self.close(), self.sent_time_logs()), ([CLOSED], {}))     # 30 s of each of two roles
        self.assertNotIn('time_logs_on_board', self.record())

    def test_the_date_is_that_of_the_close_also_when_midnight_passes_before_the_request(self):
        self.write_and_review(60, 0)
        self.merge()
        self.time = datetime(2026, 12, 24, 23, 59, 59)

        def after_midnight():
            self.time = datetime(2026, 12, 25, 0, 0, 3)
        self.server.meanwhile = after_midnight      # at the comment with the table
        self.close()
        self.assertEqual(self.server.writes[-1][2], {'spent_date': '2026-12-24', 'minutes_spent': 1, 'note': WRITING})

    def test_time_without_a_role_in_the_record_is_named_once_and_not_logged(self):
        self.write_and_review(120, 180)
        self.merge()
        record = self.record()
        for entry in record['history']:
            if entry.get('status') in ('implementing', 'filter'):       # the filter took no time
                del entry['role']
        write_record(self.cfg, record)
        self.assertEqual(self.close(), [
            f'{NOT_SHOWN}the record names no role for some of the time of writing: that time is not logged', CLOSED])
        self.assertEqual(self.sent_time_logs(), {REVIEW: 3})

    def test_without_the_plugin_one_line_names_every_time_log(self):
        self.write_and_review(120, 180)
        self.merge(verify=60)
        self.server.time_logging = False
        self.assertEqual(self.close(), [
            f'{NOT_SHOWN}paca 404: nothing was changed: the plugin Time Logging is not installed in Paca or is '
            f'switched off; missing: {WRITING}, {REVIEW}, {VERIFY} (no command tries again)', CLOSED])
        self.assertEqual(self.sent_time_logs(), {WRITING: 2})
        self.assert_nothing_is_sent_again()

    def test_after_the_first_failure_nothing_more_is_sent_and_one_line_says_what_is_missing(self):
        several_lines = b'{\n "error": "no\r\nright"\n}'
        for name, fails_at, fail, arrives, ends in (
                ('the first is refused', 1, lambda: self.fail_with(403, several_lines), 0,
                 f'; not confirmed: {WRITING}; not sent: {REVIEW}, {VERIFY} (no command tries again)'),
                ('the second is done and its answer is lost', 2, lambda: setattr(
                    self.server, 'lose', lambda paca: paca.answer(502, several_lines)), 2,
                 f'; not confirmed: {REVIEW}; not sent: {VERIFY} (no command tries again)'),
                ('no answer to the last', 3, lambda: self.fail_with(0, b''), 2,
                 f'; not confirmed: {VERIFY} (no command tries again)')):
            with self.subTest(name):
                self.setUp()
                self.cfg['paca']['custom_fields']['fix_rounds'] = 'cost'
                self.write_and_review(120, 180)
                self.merge(verify=60)
                self.server.meanwhile = lambda: len(self.sent_time_logs()) == fails_at and fail()
                missing, closed = self.close()
                self.assertTrue(missing.startswith(f'{NOT_SHOWN}paca ') and missing.endswith(ends), missing)
                self.assertEqual((closed, len(self.sent_time_logs())), (CLOSED, fails_at))
                logged = [a for a in self.server.activities[456] if a['activity_type'] == 'task.time_log.created']
                self.assertEqual(len(logged), arrives)
                record = self.record()
                self.assertEqual((record['state'], len(record['time_logs_on_board']['confirmed'])),
                                 ('merged', fails_at - 1))
                self.assertTrue(record['table_on_board']['comment'])        # the table and the numbers are there
                self.assertEqual(self.item(S)['custom_fields'], {'cost': 0})
                self.assert_nothing_is_sent_again()

    def fail_with(self, *answer):
        self.server.instead = answer

    def test_the_record_has_the_mark_before_the_first_request_so_a_command_that_is_cut_off_sends_none_twice(self):
        self.write_and_review(120, 180)
        self.merge()
        at_the_request = []

        def cut_off(*_):
            at_the_request.append(self.record())
            raise KeyboardInterrupt
        with mock.patch.object(Paca, 'log_time', cut_off), self.assertRaises(KeyboardInterrupt):
            self.close()
        [record] = at_the_request
        self.assertEqual((record['state'], record['history'][-1]['event'], record['time_logs_on_board']),
                         ('merged', 'close', {'confirmed': []}))
        self.assertTrue(record['table_on_board']['comment'])
        self.assertEqual(self.record(), record)
        self.assert_nothing_is_sent_again()

    def test_the_switch_adds_the_time_logs_and_changes_no_other_request_and_no_value_of_stats(self):
        requests, stats = [], []
        for switch in (False, True):
            self.setUp()
            self.cfg['paca']['time_logging'] = switch
            self.write_and_review(120, 0)
            self.merge()
            self.server.seen.clear()
            self.assertEqual(self.close(), [CLOSED])
            requests.append((self.server.seen, [(path, body) for _, path, body, _ in self.server.writes]))
            stats.append(json.loads(self.st('stats', '--json')))
        (reads, [comment]), (reads_with_it, [comment_with_it, _]) = requests
        self.assertEqual((reads, comment), (reads_with_it, comment_with_it))
        self.assertEqual(stats[0], stats[1])


if __name__ == '__main__':
    unittest.main()
