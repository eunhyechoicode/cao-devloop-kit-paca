"""What devloop story tells about a Story without changing it: the minutes by step that stats counts, and its
table of the whole Story."""
import json
import unittest

from shared.story.records import write_record
from tests.helpers.story import S, StoryCase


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
        'devloop-conductor': {'model': 'model-1', 'effort': 'high'},
        'devloop-developer': {'not_recorded': 'the role is not there'}}}}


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
                                            'commit of the kit', 'model and effort of each role', 'agent tools')])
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
            'version': 1, 'story': S, 'total_seconds': 48 * 60,
            'part_seconds': {
                'team_preparation': {'not_measured': 'there was no clearing before the Story'}, 'implementing': 240,
                'fixing': 300, 'review': 180, 'filter': 240, 'build_and_test': 420, 'final_review': 480,
                'waiting_for_merge': 540, 'stopped': 360, 'rest': 120},
            'stopped_seconds': {'DEPENDENCY': 360},
            'counts': {'tasks_by_lane': {'normal': 1, 'hard': 2}, 'tasks_without_lane': 6, 'failed_reviews': 2,
                       'failed_filters': 1, 'failed_reviews_passed_by_filter': 1, 'fix_rounds': 5,
                       'failed_verifies': 3, 'failed_final_reviews': 1},
            'size': {'additions': 120, 'deletions': 45, 'changed_files': 0},
            'settings': {'kit_commit': 'abc123', 'agent_tools': ['semble', 'agentsview'], 'team': {
                'devloop-conductor': {'model': 'model-1', 'effort': 'high'},
                'devloop-developer': {'not_measured': 'the role is not there'}}}})
        self.assertNotIn('PRIVATE', printed)


if __name__ == '__main__':
    unittest.main()
