"""Where the time of a whole Story went and how often its work came back, measure_story(), which role worked in it,
seconds_by_step_and_role(), and which roles had work between two times, roles_with_work()."""
import unittest

from shared.story.timing import NotMeasured, StoryPart, measure_story, roles_with_work, seconds_by_step_and_role


def at(minute):
    return f'2026-12-17T{3 + minute // 60:02d}:{minute % 60:02d}:00Z'


def entry(minute, event, **fields):
    return {'at': at(minute), 'event': event, **fields}


def step(minute, status, task='K-2', **role):
    return entry(minute, 'task', task=task, status=status, **role)


def block(minute, reason):
    return entry(minute, 'block', reason=reason, note='')


def resume(minute, reason):
    return entry(minute, 'resume', reason=reason, note='')


def result(minute, stage, verdict):
    return entry(minute, 'pr-result', stage=stage, verdict=verdict, head='a')


def review(task, stage, verdict, head):
    return entry(0, 'review', task=task, stage=stage, verdict=verdict, head=head)


def measure(*entries, **record):
    return measure_story({'tasks': [], 'history': [entry(0, 'open'), *entries], **record})


class MeasureStoryTest(unittest.TestCase):
    def assert_minutes(self, expected, *entries, stopped=None):
        """The minutes of each part that has any, and of each reason of a stop."""
        measured = measure(*entries)
        parts, reasons = measured['part_seconds'], measured['stopped_seconds']
        self.assertEqual({part: seconds / 60 for part, seconds in parts.items()
                          if part != StoryPart.TEAM_PREPARATION and seconds}, expected)
        self.assertEqual({reason: seconds / 60 for reason, seconds in reasons.items()}, stopped or {})

    def test_each_moment_belongs_to_one_part_and_the_parts_add_up_to_the_total(self):
        measured = measure_story({'tasks': [], 'clearing': {'state': 'cleared', 'asked_at': at(0)}, 'history': [
            entry(5, 'open'), step(12, 'implementing'), step(23, 'review'), step(36, 'filter'), step(53, 'fixing'),
            step(72, 'review'), step(95, 'filter'), step(124, 'done'), entry(155, 'verify'),
            result(192, 'verify', 'PASS'), result(233, 'final', 'PASS'), entry(233, 'armed'), entry(276, 'merged'),
            block(280, 'AFTER_MERGE'), resume(327, 'AFTER_MERGE'), entry(380, 'close')]})
        self.assertEqual({part: seconds / 60 for part, seconds in measured['part_seconds'].items()}, {
            'team_preparation': 5, 'implementing': 11, 'fixing': 19, 'review': 13 + 23, 'filter': 17 + 29,
            'build_and_test': 37, 'final_review': 41, 'waiting_for_merge': 43, 'stopped': 47,
            'rest': 7 + 31 + 4 + 53})
        self.assertEqual(measured['total_seconds'], 380 * 60)
        self.assertEqual(sum(measured['part_seconds'].values()), 380 * 60)

    def test_a_stop_takes_the_time_from_the_step_that_it_overlaps(self):
        self.assert_minutes({'implementing': 3 + 5 + 13, 'stopped': 7 + 11}, step(0, 'implementing'),
                            block(3, 'DEPENDENCY'), resume(10, 'DEPENDENCY'), block(15, 'INFRASTRUCTURE'),
                            resume(26, 'INFRASTRUCTURE'), step(39, 'done'),
                            stopped={'DEPENDENCY': 7, 'INFRASTRUCTURE': 11})

    def test_of_two_open_stops_the_one_that_began_last_counts(self):
        for name, stopped, rest, entries in (
                ('another reason replaces the open stop', {'DEPENDENCY': 2, 'AGENT_FAILURE': 4}, 1 + 5,
                 [block(1, 'DEPENDENCY'), block(3, 'AGENT_FAILURE'), resume(7, 'AGENT_FAILURE'), entry(12, 'sync')]),
                ('Refinement lies over it, also when it gets a better note', {'RETRY_LIMIT': 2 + 11, 'REFINEMENT': 12},
                 1 + 14, [block(1, 'RETRY_LIMIT'), block(3, 'REFINEMENT'), block(8, 'RETRY_LIMIT'),
                          resume(15, 'REFINEMENT'), resume(26, 'RETRY_LIMIT'), entry(40, 'sync')]),
                ('one that begins after Refinement', {'REFINEMENT': 3 + 11, 'DEPENDENCY': 5, 'HUMAN_DECISION': 7},
                 1 + 2, [block(1, 'REFINEMENT'), block(4, 'DEPENDENCY'), block(9, 'HUMAN_DECISION'),
                         resume(16, 'HUMAN_DECISION'), resume(27, 'REFINEMENT'), entry(29, 'sync')]),
                ('the merge ends the other stop', {'DEPENDENCY': 3}, 1 + 5,
                 [block(1, 'DEPENDENCY'), entry(4, 'merged'), entry(9, 'sync')]),
                ('and never Refinement', {'DEPENDENCY': 2, 'REFINEMENT': 12}, 1 + 11,
                 [block(1, 'REFINEMENT'), block(3, 'DEPENDENCY'), entry(5, 'merged'), resume(15, 'REFINEMENT'),
                  entry(26, 'sync')]),
                ('the end of the Story ends both', {'DEPENDENCY': 2, 'REFINEMENT': 5}, 1 + 7,
                 [block(1, 'DEPENDENCY'), block(3, 'REFINEMENT'), entry(8, 'close'), entry(15, 'ack')])):
            with self.subTest(name):
                self.assert_minutes({'stopped': sum(stopped.values()), 'rest': rest}, *entries, stopped=stopped)

    def test_an_entry_under_a_stop_still_changes_the_step(self):
        self.assert_minutes({'build_and_test': 7, 'stopped': 11, 'rest': 2 + 13}, entry(2, 'verify'),
                            block(9, 'RETRY_LIMIT'), result(9, 'verify', 'FAIL'), resume(20, 'RETRY_LIMIT'),
                            entry(33, 'sync'), stopped={'RETRY_LIMIT': 11})

    def test_the_final_review_starts_only_when_build_and_test_have_passed(self):
        self.assert_minutes({'build_and_test': 3, 'final_review': 7, 'rest': 1 + 13}, entry(1, 'verify'),
                            result(4, 'verify', 'PASS'), result(11, 'final', 'FAIL'), entry(24, 'sync'))
        for verdict in ('FAIL', 'ENV_FAIL'):
            with self.subTest(verdict):
                self.assert_minutes({'build_and_test': 3, 'rest': 1 + 7}, entry(1, 'verify'),
                                    result(4, 'verify', verdict), entry(11, 'sync'))

    def test_what_ends_the_wait_for_the_merge(self):
        for event in ('merged', 'disarmed', 'switched-off', 'close'):
            with self.subTest(event):
                self.assert_minutes({'waiting_for_merge': 5, 'rest': 1 + 11}, entry(1, 'armed'), entry(6, event),
                                    entry(17, 'ack'))
        self.assert_minutes({'waiting_for_merge': 3, 'build_and_test': 16, 'rest': 1}, entry(1, 'armed'),
                            entry(4, 'verify'), entry(9, 'disarmed'), entry(20, 'sync'))

    def test_a_result_that_comes_in_while_auto_merge_is_on_does_not_end_the_wait(self):
        self.assert_minutes({'build_and_test': 1, 'final_review': 1, 'waiting_for_merge': 2 + 5, 'rest': 1 + 1 + 1},
                            entry(1, 'verify'), result(2, 'verify', 'PASS'), result(3, 'final', 'PASS'),
                            entry(4, 'armed'), result(6, 'final', 'FAIL'), entry(11, 'disarmed'), entry(12, 'sync'))

    def test_an_answer_about_the_pull_request_does_not_end_the_work_on_a_task(self):
        self.assert_minutes({'build_and_test': 3, 'implementing': 16, 'rest': 1}, entry(1, 'verify'),
                            step(4, 'implementing'), result(9, 'verify', 'PASS'), step(20, 'done'))

    def test_the_step_of_a_task_ends_when_the_task_leaves_the_team(self):
        for name, ends, leaves in (
                ('dropped', True, entry(6, 'drop-task', task='K-2')),
                ("a person's now", True, entry(6, 'keep', task='K-2', field='assignees')),
                ('only its status stays', False, entry(6, 'keep', task='K-2', field='status')),
                ('another task is dropped', False, entry(6, 'drop-task', task='K-3'))):
            with self.subTest(name):
                self.assert_minutes({'fixing': 5, 'rest': 1 + 11} if ends else {'fixing': 5 + 11, 'rest': 1},
                                    step(1, 'fixing'), leaves, entry(17, 'sync'))

    def test_without_the_start_of_a_clearing_the_preparation_is_not_measured_and_the_record_says_why(self):
        for record, why in (({}, NotMeasured.NOT_RECORDED), ({'clearing': None}, NotMeasured.NO_CLEARING),
                            ({'clearing': {'state': 'skipped'}}, NotMeasured.SKIPPED)):
            with self.subTest(why):
                measured = measure(entry(7, 'sync'), **record)
                self.assertIs(measured['part_seconds']['team_preparation'], why)
                self.assertEqual(measured['total_seconds'], 7 * 60)

    def test_how_often_work_came_back(self):
        task = lambda key, rounds, **fields: {'key': key, 'rounds': rounds, 'owner': 'ai', **fields}
        counts = measure(
            review('K-2', 'review', 'FAIL', 'a'), review('K-2', 'filter', 'PASS', 'a'),     # the filter's pass
            review('K-3', 'review', 'FAIL', 'a'), review('K-3', 'filter', 'FAIL', 'a'),
            review('K-3', 'review', 'PASS', 'a'), review('K-3', 'filter', 'PASS', 'a'),     # the review's own pass
            review('K-4', 'review', 'FAIL', 'a'), review('K-4', 'filter', 'FAIL', 'a'),
            review('K-4', 'review', 'FAIL', 'b'), review('K-4', 'filter', 'FAIL', 'b'),
            review('K-4', 'filter', 'PASS', 'c'),                                           # another commit
            review('K-9', 'review', 'FAIL', 'a'), review('K-9', 'filter', 'PASS', 'a'),     # a person's task
            review('K-8', 'review', 'FAIL', 'd'), review('K-5', 'filter', 'PASS', 'd'),     # a dropped, another task
            *[result(0, 'verify', verdict) for verdict in ('FAIL', 'ENV_FAIL', 'FAIL', 'PASS')],
            result(0, 'final', 'FAIL'),
            tasks=[task('K-2', 0, lane='normal'), task('K-3', 1, lane='hard'), task('K-4', 4, lane='hard'),
                   task('K-5', 0, lane='hard'), task('K-6', 0, lane=None), {'key': 'K-7', 'rounds': 2},
                   {**task('K-9', 8, lane='hard'), 'owner': 'human'}])['counts']
        self.assertEqual(counts, {
            'tasks_by_lane': {'normal': 1, 'hard': 3}, 'tasks_without_lane': 2, 'failed_reviews': 5,
            'failed_filters': 3, 'failed_reviews_passed_by_filter': 1, 'fix_rounds': 7, 'failed_verifies': 2,
            'failed_final_reviews': 1})

    def test_a_story_that_was_just_opened_and_one_that_is_under_way(self):
        self.assertEqual(measure()['total_seconds'], 0)
        self.assert_minutes({'implementing': 4, 'stopped': 5, 'rest': 1}, step(1, 'implementing'),
                            block(5, 'DEPENDENCY'), entry(10, 'sync'), stopped={'DEPENDENCY': 5})


class SecondsByStepAndRoleTest(unittest.TestCase):
    def assert_minutes(self, expected, *entries):
        """The minutes of each part and role; those of a part are the minutes that measure_story() gives it."""
        history = [entry(0, 'open'), *entries]
        seconds_by, part_seconds = seconds_by_step_and_role(history), measure(*entries)['part_seconds']
        self.assertEqual({by: seconds / 60 for by, seconds in seconds_by.items() if seconds}, expected)
        for part in ('implementing', 'fixing', 'review', 'filter', 'build_and_test', 'final_review'):
            self.assertEqual(sum(seconds for (of, _), seconds in seconds_by.items() if of == part), part_seconds[part])

    def test_each_step_goes_to_the_role_of_the_entry_that_began_it_over_all_tasks(self):
        self.assert_minutes(
            {('implementing', 'dev'): 3 + 29, ('review', 'rev'): 5, ('filter', 'fil'): 7, ('fixing', 'dev'): 11,
             ('review', 'rev-hard'): 13, ('filter', 'fil-hard'): 17, ('implementing', 'dev-hard'): 19,
             ('build_and_test', 'devloop-reviewer-hard'): 31, ('final_review', 'devloop-conductor'): 37},
            step(1, 'implementing', role='dev'), step(4, 'review', role='rev'),
            entry(6, 'review', task='K-2', stage='review', verdict='FAIL', head='a'),       # it ends no step
            step(9, 'filter', role='fil'), step(16, 'fixing', role='dev'), step(27, 'review', role='rev-hard'),
            step(40, 'filter', role='fil-hard'), step(57, 'done'), step(59, 'implementing', 'K-3', role='dev-hard'),
            step(78, 'done', 'K-3'), step(80, 'implementing', 'K-4', role='dev'), step(109, 'done', 'K-4'),
            entry(110, 'verify'), result(141, 'verify', 'PASS'), result(178, 'final', 'PASS'), entry(179, 'armed'),
            entry(200, 'merged'), entry(205, 'close'))

    def test_a_stop_and_what_takes_the_task_from_the_team_end_the_time_of_the_role(self):
        for leaves in (entry(20, 'drop-task', task='K-2'), entry(20, 'keep', task='K-2', field='assignees')):
            with self.subTest(leaves['event']):
                self.assert_minutes({('review', 'rev'): 3 + 6}, step(1, 'review', role='rev'), block(4, 'DEPENDENCY'),
                                    resume(14, 'DEPENDENCY'), leaves, entry(40, 'sync'))

    def test_a_step_whose_entry_names_no_role_stays_apart(self):
        self.assert_minutes({('implementing', None): 3, ('implementing', 'dev'): 5}, step(1, 'implementing'),
                            step(4, 'implementing', role='dev'), step(9, 'done'))


class RolesWithWorkTest(unittest.TestCase):
    def assert_roles(self, expected, start, end, *entries):
        """Besides the conductor. The times are those of an entry of the record's `sessions`, without the date."""
        history = [entry(0, 'open'), *entries, entry(59, 'close')]
        found = roles_with_work(history, f'2026-12-17T03:{start}Z', f'2026-12-17T03:{end}Z')
        self.assertEqual(found, {'devloop-conductor', *expected})

    def test_a_role_has_work_from_the_entry_to_the_end_of_its_part_and_in_a_stop_inside_it(self):
        entries = (step(10, 'implementing', role='dev'), block(12, 'DEPENDENCY'), resume(16, 'DEPENDENCY'),
                   step(20, 'review', role='rev'), step(25, 'done'), entry(30, 'verify'), block(32, 'DEPENDENCY'),
                   resume(36, 'DEPENDENCY'), result(40, 'verify', 'PASS'), result(45, 'final', 'PASS'))
        for start, end, *expected in (
                ('05:00.000', '06:00.000'), ('11:00.000', '11:30.000', 'dev'), ('13:00.000', '14:00.000', 'dev'),
                ('18:00.000', '22:00.000', 'dev', 'rev'), ('26:00.000', '27:00.000'),
                ('33:00.000', '34:00.000', 'devloop-reviewer-hard'), ('41:00.000', '42:00.000'),
                ('00:00.000', '59:00.000', 'dev', 'rev', 'devloop-reviewer-hard')):
            with self.subTest(start):
                self.assert_roles(expected, start, end, *entries)

    def test_the_times_are_compared_as_whole_seconds_at_both_ends(self):
        entries = step(10, 'implementing', role='dev'), step(20, 'done')
        for start, end, *expected in (
                ('05:00.000', '09:59.999'), ('05:00.000', '10:00.000', 'dev'),
                ('20:00.999', '25:00.000', 'dev'), ('20:01.000', '25:00.000')):
            with self.subTest(start=start, end=end):
                self.assert_roles(expected, start, end, *entries)

    def test_a_step_of_zero_seconds_counts(self):
        self.assert_roles(['fil'], '10:00.250', '10:00.750', step(10, 'filter', role='fil'), step(10, 'done'))

    def test_a_step_whose_entry_names_no_role_is_none_in_its_time_only(self):
        entries = step(10, 'implementing'), step(20, 'review', role='rev'), step(30, 'done')
        self.assert_roles([None], '12:00.000', '13:00.000', *entries)
        self.assert_roles(['rev'], '22:00.000', '23:00.000', *entries)


if __name__ == '__main__':
    unittest.main()
