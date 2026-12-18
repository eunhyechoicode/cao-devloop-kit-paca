"""One Story from Ready to the gate with Jira on: linked Tasks and Bugs, who moves what, stops and
the way back. Jira and GitHub are stand-ins; nothing leaves the machine."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'bin'))
import story as story_cli  # noqa: E402
from flow import STORY_MOVES, TASK_MOVES, status_key  # noqa: E402
from workplace import load, problems  # noqa: E402

S = 'APPAI-456'


def sha(n):
    return f'{n:040x}'


class FakeJira:
    """The read side of jira_client.Jira over a dict of work items."""

    def __init__(self):
        self.items = {S: {'key': S, 'id': '200', 'project': 'APPAI', 'type': 'Story', 'status': 'Ready',
                          'delegation_id': '100123', 'labels': [], 'summary': 'Login'}}
        self.links, self.fields, self.reads = [], {}, 0

    def add(self, key, kind='Task', labels=(), status='To Do', linked=True):
        self.items[key] = {'key': key, 'type': kind, 'status': status, 'labels': list(labels), 'summary': f'do {key}'}
        if linked:
            self.links.append(key)

    def story(self, key):
        return dict(self.items[key])

    def linked_work(self, key):
        self.reads += 1
        return [dict(self.items[k]) for k in self.links]

    def field(self, key, field_id):
        return self.fields.get(field_id)


class JiraCase(unittest.TestCase):
    """Runs story.py in this process against a fresh state folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = load(ROOT)
        with open(os.path.join(ROOT, 'workplace.json')) as fh:
            base = json.load(fh)
        self.cfg.update({k: base[k] for k in ('jira', 'jira_dispatch', 'merge_policy', 'limits', 'doc_tasks')})
        self.cfg['repo'], self.cfg['owner_login'] = 'owner/repo', 'owner'
        self.cfg['jira']['fields'] = {'delegation_id': 'customfield_10001', 'blocked_reason': 'customfield_10002',
                                      'resume_status': 'customfield_10003', 'result_summary': 'customfield_10004'}
        self.cfg['state_dir'] = os.path.join(self.tmp.name, 'state')
        self.jira, self.merged = FakeJira(), False

    def run_cli(self, *args, code=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                story_cli.main(list(args), cfg=self.cfg, jira=self.jira, pull=self.pull)
                got = 0
            except SystemExit as exc:
                got = exc.code or 0
                if isinstance(got, str):
                    out.write(got)
                    got = 1
        self.assertEqual(got, code, out.getvalue())
        self.out = out.getvalue()
        self.apply_jira(self.out)
        return self.out

    def apply_jira(self, text):
        """Do what the conductor does with the printed JIRA lines. Jira only offers the documented
        transitions, so a line that needs another one fails here."""
        for key, status in re.findall(r'^JIRA (\S+) -> ([A-Za-z ]+?)(?: \||$)', text, re.M):
            was, to = (status_key(self.cfg, x) for x in (self.jira.items[key]['status'], status))
            self.assertIn(to, (was, *(STORY_MOVES if self.jira.items[key]['type'] == 'Story' else TASK_MOVES).get(was, ())), f'{key}: {was} -> {to}')
            self.jira.items[key]['status'] = status

    def st(self, cmd, *args, code=0):
        return self.run_cli(cmd, '--story', S, *args, code=code)

    def pull(self, number):
        return {'state': 'closed' if self.merged else 'open', 'merged': self.merged, 'head': {'sha': self.record()['pr_head']},
                'merge_commit_sha': sha(99), 'merged_at': '2026-12-16T00:00:00Z'}

    def record(self):
        with open(os.path.join(self.cfg['state_dir'], 'stories', S + '.json')) as fh:
            return json.load(fh)

    def next(self):
        return self.st('next').strip()

    def status(self, key=S):
        return self.jira.items[key]['status']

    def open(self, code=0):
        return self.st('open', '--summary', 'Login', '--branch', f'story/{S}-login', '--base-sha', sha(1),
                       '--delegation-id', '100123', code=code)

    def do_task(self, key, n):
        self.st('task', '--task', key, '--status', 'implementing', '--lane', 'normal')
        self.st('task', '--task', key, '--status', 'review', '--base', sha(n - 1), '--head', sha(n))
        self.st('review', '--task', key, '--stage', 'review', '--verdict', 'PASS', '--head', sha(n), '--report', 'r')
        self.st('task', '--task', key, '--status', 'filter')
        self.st('review', '--task', key, '--stage', 'filter', '--verdict', 'PASS', '--head', sha(n), '--report', 'r')
        self.st('task', '--task', key, '--status', 'done')

    def result(self, stage, verdict, head, code=0, report='r'):
        return self.st('pr-result', '--stage', stage, '--verdict', verdict, '--head', head, '--report', report, code=code)

    def to_pull_request(self):
        """Open, one task done, the pull request open on head 20."""
        self.open()
        self.jira.add('APPAI-457', labels=['ai'])
        self.st('sync')
        self.st('planned')
        self.do_task('APPAI-457', 10)
        self.st('sync')
        self.st('pr', '--number', '7', '--head', sha(20))

    def to_gate(self, head=20):
        self.st('verify', '--head', sha(head))
        self.result('verify', 'PASS', sha(head))
        self.result('final', 'PASS', sha(head))


class AdmissionTest(JiraCase):
    def test_only_a_ready_delegated_story_of_this_project_starts(self):
        for change in ({'status': 'To Do'}, {'status': 'Blocked'}, {'type': 'Task'}, {'delegation_id': ''},
                       {'project': 'APP'}, {'delegation_id': '999'}):
            before = dict(self.jira.items[S])
            self.jira.items[S].update(change)
            self.assertIn('NOT_ADMITTED', self.open(code=1), change)
            self.jira.items[S] = before
        self.assertIn(f'JIRA {S} -> In Progress', self.open())
        self.assertIn('EXISTS', self.open(code=1))

    def test_one_delegation_runs_once_and_one_story_at_a_time(self):
        self.open()
        other = {'key': 'APPAI-500', 'id': '201', 'project': 'APPAI', 'type': 'Story', 'status': 'Ready',
                 'summary': 'x', 'delegation_id': '100124'}
        self.jira.items['APPAI-500'] = other
        args = ('open', '--story', 'APPAI-500', '--summary', 'x', '--branch', 'b', '--base-sha', sha(1))
        self.assertIn('ACTIVE ' + S, self.run_cli(*args, code=1))
        self.assertIn('REFUSED stop', self.st('close', '--result', 'abandoned', code=1))
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'given up')
        self.st('close', '--result', 'abandoned')
        self.assertEqual(self.status(), 'Blocked')
        other['delegation_id'] = '100123'
        self.assertIn('DUPLICATE', self.run_cli(*args, code=1))
        other['delegation_id'] = '100124'
        self.run_cli(*args)

    def test_wrong_settings_stop_the_start(self):
        self.cfg['jira']['statuses']['ai_ready'] = 'AI Ready'
        self.assertIn('jira.statuses.ai_ready is from an older kit', self.open(code=1))


class LinkTest(JiraCase):
    def test_next_asks_for_a_plan_after_the_first_look_at_jira(self):
        self.open()
        self.assertTrue(self.next().startswith('SYNC_FIRST'))
        self.st('sync')
        self.assertTrue(self.next().startswith('PLAN'))
        self.st('planned', code=1)

    def test_a_restart_in_the_middle_of_the_split_goes_on_splitting(self):
        self.open()
        self.jira.add('APPAI-457', labels=['ai'])      # one of several, or one a person had linked before
        self.st('sync')
        self.assertTrue(self.next().startswith('PLAN'))
        self.assertIn('recorded so far: APPAI-457', self.next())
        self.st('add-task', '--task', 'APPAI-458', '--summary', 'b')
        self.assertIn('REFUSED run story.py sync', self.st('planned', code=1))
        self.jira.add('APPAI-458', labels=['ai'])
        self.st('sync')
        self.st('planned')
        self.assertTrue(self.next().startswith('NEXT APPAI-457'))

    def test_a_task_nobody_wants_any_more_can_go(self):
        self.to_pull_request()
        self.jira.add('APPAI-458', labels=['ai'])
        self.st('sync')
        self.jira.links = []                            # a person removed both links on purpose
        self.assertIn('SYNC_PROBLEMS 2', self.st('sync', code=10))
        self.assertIn('DROPPED APPAI-458', self.st('drop-task', '--task', 'APPAI-458', '--note', 'not wanted'))
        self.assertIn('stays in the record', self.st('drop-task', '--task', 'APPAI-457', '--note', 'deleted in Jira'))
        self.st('sync')
        self.assertEqual([t['key'] for t in self.record()['tasks']], ['APPAI-457'])
        self.assertTrue(self.next().startswith('VERIFY'))
        self.jira.add('APPAI-459', labels=['ai'])
        self.st('sync')
        self.st('task', '--task', 'APPAI-459', '--status', 'fixing')        # never got through its reviews
        self.jira.links.remove('APPAI-459')
        self.st('drop-task', '--task', 'APPAI-459', '--note', 'n')
        self.st('sync')
        self.assertEqual([t['key'] for t in self.record()['tasks']], ['APPAI-457'])

    def test_a_task_a_person_linked_joins_the_list_once(self):
        self.open()
        self.jira.add('APPAI-457')               # no label: the AI's
        self.jira.add('APPAI-458', 'Bug', ['ai'])
        self.jira.items['APP-123'] = {'key': 'APP-123', 'type': 'Story', 'status': 'Delegated', 'labels': [], 'summary': 'o'}
        self.jira.links.append('APP-123')        # the person's original is linked too
        self.assertIn('NEW APPAI-457 Task owner=ai', self.st('sync'))
        self.assertIn('new=0', self.st('sync'))
        tasks = self.record()['tasks']
        self.assertEqual([(t['key'], t['type'], t['source'], t['owner']) for t in tasks],
                         [('APPAI-457', 'Task', 'manual', 'ai'), ('APPAI-458', 'Bug', 'manual', 'ai')])

    def test_a_failed_link_is_found_and_the_key_is_kept(self):
        self.open()
        self.jira.add('APPAI-457', labels=['ai'], linked=False)
        self.st('add-task', '--task', 'APPAI-457', '--summary', 'a')
        self.assertIn('UNLINKED APPAI-457', self.st('sync', code=10))
        self.assertTrue(self.next().startswith('SYNC_FIRST'))
        self.assertIn('ALREADY_ADDED', self.st('add-task', '--task', 'APPAI-457', '--summary', 'a'))
        self.jira.links.append('APPAI-457')
        self.st('sync')
        self.assertTrue(self.next().startswith('PLAN'))

    def test_label_conflicts_stop_the_loop(self):
        self.open()
        for labels, kind in ((['ai', 'human'], 'Task'), (['after-merge'], 'Task'), (['ai', 'after-merge'], 'Task'),
                             (['human'], 'Bug')):
            self.jira.links = []
            self.jira.add('APPAI-457', kind, labels)
            self.assertIn('LABEL_CONFLICT APPAI-457', self.st('sync', code=10), labels)

    def test_a_persons_task_follows_jira_and_is_never_done_for_them(self):
        self.open()
        self.jira.add('APPAI-457', labels=['human'])
        self.st('sync')
        self.st('planned')
        self.assertTrue(self.next().startswith('WAIT_HUMAN APPAI-457'))
        self.st('task', '--task', 'APPAI-457', '--status', 'implementing', code=1)
        self.jira.items['APPAI-457']['status'] = 'Done'
        self.assertIn('CHANGED APPAI-457 status=done', self.st('sync'))
        self.jira.items['APPAI-457']['status'] = 'In Progress'   # reopened by the person
        self.assertIn('CHANGED APPAI-457 status=todo', self.st('sync'))

    def test_links_from_a_file_when_the_script_cannot_read_jira(self):
        self.open()
        self.jira, path = None, os.path.join(self.tmp.name, 'links.json')
        with open(path, 'w') as fh:
            json.dump([{'key': 'APPAI-457', 'type': 'Task', 'status': 'To Do', 'labels': ['ai'], 'summary': 'a'}], fh)
        self.st('sync', code=1)
        self.assertIn('NEW APPAI-457', self.st('sync', '--links', path))
        with open(path, 'w') as fh:
            json.dump([{'key': 'APPAI-457', 'type': 'Task', 'status': 'To Do'}], fh)
        self.assertIn('REFUSED --links', self.st('sync', '--links', path, code=1))

    def apply_jira(self, text):
        if self.jira:
            super().apply_jira(text)

    def test_an_unreadable_jira_changes_nothing(self):
        from jira_client import JiraError
        self.open()
        before = self.record()

        def down(key):
            raise JiraError(503, 'down')
        self.jira.linked_work = down
        self.assertIn('JIRA_UNREADABLE', self.st('sync', code=1))
        self.assertEqual(self.record(), before)


class StatusTest(JiraCase):
    def test_the_story_stays_in_progress_while_tasks_are_reviewed(self):
        self.open()
        self.jira.add('APPAI-457', labels=['ai'])
        self.st('sync')
        self.st('task', '--task', 'APPAI-457', '--status', 'implementing', '--lane', 'hard')
        self.assertEqual((self.status(), self.status('APPAI-457')), ('In Progress', 'In Progress'))
        self.st('task', '--task', 'APPAI-457', '--status', 'review', '--head', sha(10), code=1)     # the base is missing
        self.st('task', '--task', 'APPAI-457', '--status', 'review', '--base', sha(9), '--head', sha(10))
        self.assertEqual((self.status(), self.status('APPAI-457')), ('In Progress', 'Review'))
        self.st('review', '--task', 'APPAI-457', '--stage', 'review', '--verdict', 'FAIL', '--head', sha(10), '--report', 'r')
        self.st('task', '--task', 'APPAI-457', '--status', 'filter')
        self.assertEqual((self.status(), self.status('APPAI-457')), ('In Progress', 'Review'))
        self.st('review', '--task', 'APPAI-457', '--stage', 'filter', '--verdict', 'FAIL', '--head', sha(10), '--report', 'r')
        self.st('task', '--task', 'APPAI-457', '--status', 'fixing')
        self.assertEqual((self.status(), self.status('APPAI-457')), ('In Progress', 'In Progress'))

    def test_testing_then_review_then_the_gate(self):
        self.to_pull_request()
        self.assertTrue(self.next().startswith('VERIFY pr=7'))
        self.assertEqual(self.status(), 'In Progress')
        self.st('verify', '--head', sha(20))
        self.assertEqual(self.status(), 'Testing')
        self.assertTrue(self.next().startswith('VERIFY_SENT'))
        self.result('verify', 'PASS', sha(20))
        self.assertEqual(self.status(), 'Review')
        self.assertTrue(self.next().startswith('FINAL_REVIEW'))
        self.result('final', 'PASS', sha(20))
        self.assertTrue(self.next().startswith('GATE'))
        story_cli.record_armed(self.cfg, S, sha(20))
        self.assertTrue(self.next().startswith('ARMED'))

    def test_a_defect_in_the_pull_request_becomes_a_bug_with_both_reviews(self):
        for stage in ('verify', 'final'):
            with self.subTest(stage):
                self.setUp()
                self.to_pull_request()
                self.st('verify', '--head', sha(20))
                if stage == 'final':
                    self.result('verify', 'PASS', sha(20))
                self.result(stage, 'FAIL', sha(20))
                self.assertEqual(self.status(), 'In Progress')
                self.assertTrue(self.next().startswith(f'FIX_NEEDED from={stage}'))
                self.st('add-task', '--task', 'APPAI-460', '--type', 'Bug', '--summary', 'fix it')
                self.jira.add('APPAI-460', 'Bug', ['ai'])
                self.st('sync')
                self.assertTrue(self.next().startswith('NEXT APPAI-460'))
                self.st('verify', '--head', sha(30), code=1)
                self.do_task('APPAI-460', 30)
                self.st('sync')
                self.assertTrue(self.next().startswith('REFRESH_DOCS'))
                self.st('verify', '--head', sha(30), code=1)     # the records are older than the Bug
                self.st('docs', '--head', sha(31))
                self.assertIn(sha(31), self.next())
                self.assertTrue(self.next().startswith('VERIFY pr=7'))
                self.to_gate(31)
                self.assertTrue(self.next().startswith('GATE'))

    def test_without_task_records_a_fix_still_leads_to_a_new_verify(self):
        self.cfg['doc_tasks']['enabled'] = False
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.result('verify', 'FAIL', sha(20))
        self.jira.add('APPAI-460', 'Bug', ['ai'])
        self.st('sync')
        self.do_task('APPAI-460', 30)
        self.st('sync')
        self.assertEqual(self.next(), f'VERIFY pr=7 head={sha(30)}')

    def test_work_a_person_adds_while_the_pull_request_is_open_joins_the_story(self):
        self.to_pull_request()
        self.to_gate()
        self.jira.add('APPAI-461', 'Bug')
        self.assertIn('NEW APPAI-461', self.st('sync'))
        self.assertTrue(self.next().startswith('NEXT APPAI-461'))

    def test_work_added_after_arming_is_for_a_follow_up_story(self):
        self.to_pull_request()
        self.to_gate()
        story_cli.record_armed(self.cfg, S, sha(20))
        self.jira.add('APPAI-461', 'Bug')
        self.assertIn('LATE APPAI-461', self.st('sync'))
        self.assertEqual(len(self.record()['tasks']), 1)
        self.st('add-task', '--task', 'APPAI-462', '--summary', 'x', code=1)

    def test_a_result_for_an_older_head_is_refused(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.assertIn('STALE', self.result('verify', 'PASS', sha(19), code=1))


class StopTest(JiraCase):
    def test_each_step_comes_back_to_where_it_stopped(self):
        self.to_pull_request()
        steps = ((lambda: None, 'In Progress'), (lambda: self.st('verify', '--head', sha(20)), 'Testing'),
                 (lambda: self.result('verify', 'PASS', sha(20)), 'Review'))
        for act, name in steps:
            act()
            out = self.st('block', '--reason', 'DEPENDENCY', '--note', 'waits for APPAI-1')
            self.assertIn(f'JIRA {S} -> Blocked | Blocked Reason=DEPENDENCY | Resume Status={name}', out)
            self.assertEqual(self.record()['state'], 'pr')       # pr-watch keeps watching
            self.assertTrue(self.next().startswith('BLOCKED reason=DEPENDENCY'))
            out = self.st('resume', '--note', 'it arrived')
            self.assertIn(f'JIRA {S} -> {name} | clear Blocked Reason and Resume Status', out)
            self.st('sync')

    def test_a_second_reason_keeps_the_first_way_back(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'disk full')
        self.assertIn('Resume Status=Testing', self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk'))

    def test_a_result_that_arrives_during_a_stop_moves_the_way_back(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.st('block', '--reason', 'AGENT_FAILURE', '--note', 'n')
        self.result('verify', 'PASS', sha(20))
        self.assertEqual(self.status(), 'Blocked')
        self.st('resume', '--note', 'n')
        self.assertEqual(self.status(), 'Review')

    def test_a_broken_build_machine_costs_no_round_and_needs_no_commit(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.result('verify', 'ENV_FAIL', sha(20))
        self.assertEqual((self.status(), self.record()['pr_rounds']), ('Testing', 0))
        self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'no network')
        self.st('resume', '--note', 'back')
        self.assertEqual(self.status(), 'Testing')
        self.st('sync')
        self.assertTrue(self.next().startswith('VERIFY pr=7'))

    def test_the_round_limit_stops_the_story_until_a_person_allows_more(self):
        self.open()
        self.jira.add('APPAI-457', labels=['ai'])
        self.st('sync')
        self.st('planned')
        self.st('task', '--task', 'APPAI-457', '--status', 'implementing', '--lane', 'normal')
        for n in (2, 3, 4, 5):   # the first commit and three fixes: the filter fails each of them
            self.st('task', '--task', 'APPAI-457', '--status', 'review', '--base', sha(1), '--head', sha(n))
            self.st('review', '--task', 'APPAI-457', '--stage', 'review', '--verdict', 'PASS', '--head', sha(n), '--report', 'r')
            self.st('task', '--task', 'APPAI-457', '--status', 'filter')
            self.st('review', '--task', 'APPAI-457', '--stage', 'filter', '--verdict', 'FAIL', '--head', sha(n), '--report', 'r')
            out = self.st('task', '--task', 'APPAI-457', '--status', 'fixing', code=4 if n == 5 else 0)
        self.assertIn('LIMIT_EXCEEDED task_review_rounds=4 limit=3', out)
        self.assertIn('FINAL_CHECK', out)
        task, stop = self.record()['tasks'][0], self.record()['blocked']
        self.assertEqual((task['status'], task['rounds']), ('filter', 3))             # the fourth fix is not recorded
        self.assertEqual((self.status(), stop['reason'], stop['step']), ('Blocked', 'RETRY_LIMIT', 'APPAI-457:filter'))
        self.assertTrue(self.next().startswith('BLOCKED reason=RETRY_LIMIT'))
        self.st('task', '--task', 'APPAI-457', '--status', 'fixing', code=1)
        with mock.patch.object(story_cli, 'now', return_value='2030-01-01T00:00:00Z'):
            # The conductor's final check replaces the note of the same stop: one alert, not two.
            self.st('block', '--reason', 'RETRY_LIMIT', '--note', 'the same finding three times: split the task')
            self.assertEqual(self.record()['blocked'], dict(stop, note='the same finding three times: split the task'))
            self.st('resume', '--note', 'no more rounds')
            self.st('task', '--task', 'APPAI-457', '--status', 'fixing', code=4)      # stopped again at once
        self.assertEqual(self.record()['blocked']['at'], '2030-01-01T00:00:00Z')      # a new stop, a new alert
        self.assertEqual(self.record()['tasks'][0]['rounds'], 3)
        self.st('resume', '--note', 'two more', '--more-rounds', '2')
        self.assertIn('to=developer', self.st('task', '--task', 'APPAI-457', '--status', 'fixing'))
        self.assertEqual(self.record()['tasks'][0]['rounds'], 4)

    def test_the_pull_request_round_limit_stops_the_story_too(self):
        self.to_pull_request()
        for n in range(4):
            self.st('verify', '--head', sha(20))
            out = self.result('verify', 'FAIL', sha(20), code=4 if n == 3 else 0)
        self.assertIn('LIMIT_EXCEEDED pr_fix_rounds=4 limit=3', out)
        self.assertIn('FINAL_CHECK', out)
        self.assertEqual((self.status(), self.record()['blocked']['reason']), ('Blocked', 'RETRY_LIMIT'))
        self.st('verify', '--head', sha(20), code=1)
        self.st('resume', '--note', 'one more', '--more-rounds', '1')
        self.assertEqual(self.status(), 'In Progress')

    def test_fix_after_arming_asks_to_turn_auto_merge_off(self):
        self.to_pull_request()
        self.to_gate()
        story_cli.record_armed(self.cfg, S, sha(20))
        self.assertIn('DISARM', self.result('final', 'FAIL', sha(20)))
        self.assertTrue(self.next().startswith('DISARM'))         # until the gate has really done it
        story_cli.record_armed(self.cfg, S, None)
        self.assertTrue(self.next().startswith('FIX_NEEDED'))

    def test_stopping_or_giving_up_an_armed_story_turns_auto_merge_off_first(self):
        self.to_pull_request()
        self.to_gate()
        story_cli.record_armed(self.cfg, S, sha(20))
        self.assertIn('DISARM', self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n'))
        self.assertIn('then: BLOCKED', self.next())
        self.assertIn('REFUSED auto-merge is on', self.st('close', '--result', 'abandoned', code=1))
        story_cli.record_armed(self.cfg, S, None)
        self.assertTrue(self.next().startswith('BLOCKED'))
        self.st('close', '--result', 'abandoned')

    def test_auto_merge_a_person_switched_off_needs_their_word(self):
        self.to_pull_request()
        self.to_gate()
        story_cli.record_armed(self.cfg, S, sha(20))
        story_cli.record_switched_off(self.cfg, S, sha(20))
        for reason in ('DEPENDENCY', 'HUMAN_DECISION'):           # an answer to another question
            self.st('block', '--reason', reason, '--note', 'n')
            self.st('resume', '--note', 'n')
            self.assertEqual(self.record()['auto_merge_off']['head'], sha(20))
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'you switched auto-merge off: may it merge?')
        self.st('resume', '--note', 'yes', '--merge-allowed')
        self.assertNotIn('auto_merge_off', self.record())

    def test_a_closed_story_takes_no_more_changes(self):
        self.to_pull_request()
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'given up')
        self.st('close', '--result', 'abandoned')
        for args in (('resume', '--note', 'n'), ('block', '--reason', 'DEPENDENCY', '--note', 'n'), ('sync',)):
            self.assertIn('is closed', self.st(*args, code=1))
        self.assertEqual(self.next(), 'CLOSED abandoned')

    def test_reviews_count_only_for_the_range_they_were_given(self):
        self.to_pull_request()
        self.jira.add('APPAI-460', 'Bug', ['ai'])
        self.st('sync')
        key = ('task', '--task', 'APPAI-460', '--status')
        self.st(*key, 'implementing', '--lane', 'normal')
        self.st(*key, 'review', '--base', sha(20), '--head', sha(30))
        for stage in ('review', 'filter'):
            self.st('review', '--task', 'APPAI-460', '--stage', stage, '--verdict', 'PASS', '--head', sha(30), '--report', 'r')
        self.st(*key, 'done', '--base', sha(10), code=1)
        self.st(*key, 'review', '--base', sha(10), '--head', sha(30))       # wider than what they saw
        self.assertIn('review, filter PASS missing', self.st(*key, 'done', code=1))

    def test_next_shows_what_was_said_about_the_present_commit(self):
        self.open()
        self.jira.add('APPAI-457', labels=['ai'])
        self.st('sync')
        self.st('planned')
        task = ('task', '--task', 'APPAI-457', '--status')
        self.st(*task, 'implementing', '--lane', 'normal')
        self.st(*task, 'review', '--base', sha(9), '--head', sha(10))
        self.assertNotIn('review=', self.next())
        self.st('review', '--task', 'APPAI-457', '--stage', 'review', '--verdict', 'FAIL', '--head', sha(10), '--report', 'r')
        self.st(*task, 'filter')
        self.assertIn('status=filter rounds=0 lane=normal to=filter review=FAIL', self.next())   # also after a restart
        self.st('review', '--task', 'APPAI-457', '--stage', 'filter', '--verdict', 'FAIL', '--head', sha(10), '--report', 'r')
        self.assertIn('review=FAIL filter=FAIL', self.next())
        self.assertIn('rounds=1', self.st(*task, 'fixing'))
        self.st(*task, 'review', '--head', sha(11))
        self.assertNotIn('review=', self.next())                             # nobody looked at the new head yet

    def test_a_request_that_died_with_its_agent_is_sent_again(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.st('block', '--reason', 'AGENT_FAILURE', '--note', 'codex is gone')
        self.st('resume', '--note', 'it is back')
        self.st('sync')
        self.assertTrue(self.next().startswith('VERIFY pr=7'))


class StatsTest(JiraCase):
    def test_minutes_by_step_and_who_sent_it_back(self):
        self.open()
        self.jira.add('APPAI-457', labels=['ai'])
        self.st('sync')
        data = self.record()
        at = lambda minute: f'2026-12-17T03:{minute:02d}:00Z'
        step = lambda minute, status: {'at': at(minute), 'event': 'task', 'task': 'APPAI-457', 'status': status}
        data['history'] = [{'at': at(0), 'event': 'open'}, step(1, 'implementing'), step(5, 'review'),
                           step(7, 'filter'),
                           {'at': at(8), 'event': 'review', 'task': 'APPAI-457', 'stage': 'filter', 'verdict': 'FAIL'},
                           step(8, 'fixing'), step(10, 'review'), step(11, 'filter'),
                           step(12, 'done'),
                           {'at': at(20), 'event': 'merged'}]
        story_cli.write_story(self.cfg, data)
        out = self.st('stats').splitlines()
        self.assertEqual(out[0], f'STATS {S} minutes=20.0 reviews_failed=1')
        self.assertEqual(out[1], 'APPAI-457 implementing=4.0 review=3.0 filter=2.0 fixing=2.0 '
                                 'failed=filter summary=do APPAI-457')
        self.assertEqual(out[2], 'TOTAL implementing=4.0 review=3.0 filter=2.0 fixing=2.0')


class LostChangeTest(JiraCase):
    """A printed JIRA line that never reached Jira is found by the next look."""

    def lose(self, *args, **kw):
        keep, self.apply_jira = self.apply_jira, lambda text: None
        try:
            return self.st(*args, **kw)
        finally:
            self.apply_jira = keep

    def test_a_lost_status_is_repeated_step_by_step(self):
        self.lose('open', '--summary', 's', '--branch', 'b', '--base-sha', sha(1), '--delegation-id', '100123')
        self.assertEqual(self.status(), 'Ready')
        self.assertIn(f'STATUS_BEHIND {S} is Ready in Jira, the record says In Progress', self.st('sync', code=10))
        self.assertEqual(self.status(), 'In Progress')
        self.jira.add('APPAI-457', labels=['ai'])
        self.st('sync')
        self.st('planned')
        self.do_task('APPAI-457', 10)
        self.jira.items['APPAI-457']['status'] = 'To Do'
        self.assertIn('NOT_DONE_IN_JIRA', self.st('sync', code=10))
        self.assertEqual(self.status('APPAI-457'), 'Done')
        self.st('sync')
        self.st('pr', '--number', '7', '--head', sha(20))
        self.st('verify', '--head', sha(20))
        self.lose('pr-result', '--stage', 'verify', '--verdict', 'PASS', '--head', sha(20), '--report', 'r')
        self.assertIn(f'JIRA {S} -> Review', self.st('sync', code=10))
        self.st('sync')

    def test_a_stop_a_person_made_in_jira_is_never_undone(self):
        self.to_pull_request()
        self.jira.items[S]['status'] = 'Blocked'
        out = self.st('sync', code=10)
        self.assertIn('BLOCKED_IN_JIRA', out)
        self.assertNotIn('JIRA ' + S, out.replace('BLOCKED_IN_JIRA ' + S, ''))
        self.st('block', '--reason', 'AGENT_FAILURE', '--note', 'n')
        self.st('resume', '--note', 'n')
        self.st('sync')
        self.assertEqual(self.status(), 'In Progress')

    def test_a_status_with_no_way_back_is_for_a_person(self):
        self.to_pull_request()
        self.jira.items[S]['status'] = 'Done'
        self.assertIn('STATUS_CONFLICT', self.st('sync', code=10))

    def test_the_story_itself_in_a_links_file(self):
        self.open()
        jira, self.jira, path = self.jira, None, os.path.join(self.tmp.name, 'links.json')
        with open(path, 'w') as fh:
            json.dump([{'key': S, 'type': 'Story', 'status': 'Ready', 'labels': []}], fh)
        keep, self.apply_jira = self.apply_jira, lambda text: None
        self.assertIn('STATUS_BEHIND', self.st('sync', '--links', path, code=10))
        self.jira, self.apply_jira = jira, keep

    def test_new_records_after_the_review_go_through_documented_transitions(self):
        self.to_pull_request()
        self.to_gate()
        self.assertEqual(self.status(), 'Review')
        self.st('docs', '--head', sha(21))
        out = self.st('verify', '--head', sha(21))
        self.assertIn(f'JIRA {S} -> In Progress\nJIRA {S} -> Testing', out)


class SettingsTest(unittest.TestCase):
    def cfg(self, **jira):
        with open(os.path.join(ROOT, 'workplace.json')) as fh:
            cfg = json.load(fh)
        cfg['jira']['fields']['delegation_id'] = 'customfield_10001'
        cfg['jira'].update(jira)
        return cfg

    def errors(self, cfg):
        return ' '.join(problems(cfg)[0])

    def test_a_complete_setup_has_no_errors(self):
        self.assertEqual(problems(self.cfg())[0], [])

    def test_old_sub_task_and_dispatch_settings_are_named(self):
        self.assertIn('sub-tasks are not used', self.errors(self.cfg(task_type='Subtask')))
        cfg = self.cfg()
        cfg['jira_dispatch']['enabled'] = True
        self.assertIn('jira_dispatch.enabled needs', self.errors(cfg))
        cfg = self.cfg()
        cfg['jira_dispatch']['max_active_stories'] = 2
        self.assertIn('one Story at a time', self.errors(cfg))

    def test_the_author_cannot_be_an_approver(self):
        cfg = self.cfg()
        cfg['merge_policy']['approvers'] = [cfg['owner_login']]
        self.assertIn('does not let an author approve', self.errors(cfg))


if __name__ == '__main__':
    unittest.main()
