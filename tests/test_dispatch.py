"""jira-dispatch with stand-ins for Jira, CAO and GitHub: one Story, once, and nothing lost."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'jira-dispatch'))
sys.path.insert(0, os.path.join(ROOT, 'bin'))
import dispatch  # noqa: E402
import jira_client  # noqa: E402
from alerts import Store  # noqa: E402
from cao_api import CaoError  # noqa: E402
from dispatch_store import Claims, Refused  # noqa: E402

ACTIVE = ('In Progress', 'Testing', 'Review', 'Blocked')


class FakeJira:
    def __init__(self):
        self.rows, self.calls = [], 0

    def add(self, key, did='100123', status='Ready'):
        self.rows.append({'key': key, 'id': key.split('-')[1], 'summary': key, 'status': status, 'type': 'Story',
                          'project': 'APPAI', 'delegation_id': did})

    def _where(self, test):
        self.calls += 1
        return [dict(r) for r in self.rows if test(r)]

    def ready_stories(self):
        return self._where(lambda r: r['status'] == 'Ready')

    def active_stories(self):
        return self._where(lambda r: r['status'] in ACTIVE)

    def same_delegation(self, did):
        return self._where(lambda r: r['delegation_id'] == did)

    def story(self, key):
        return self._where(lambda r: r['key'] == key)[0]


class FakeCao:
    """`lose`: the message is stored but the answer never comes; `down`: nothing is stored."""

    def __init__(self):
        self.messages, self.lose, self.down, self.up = [], False, False, True

    def session_terminals(self, session):
        return [{'id': 'c1'}] if self.up else []

    def deliver(self, tid, sender, message):
        if self.down:
            raise CaoError(0, 'down')
        self.messages.append({'message': message, 'sender_id': sender})
        if self.lose:
            raise CaoError(0, 'timeout')
        return True, {}

    def inbox(self, tid, limit=50, sender_id=None):
        return [m for m in self.messages if sender_id in (None, m['sender_id'])]


class FakeGitHub:
    def __init__(self):
        self.refs, self.pulls = [], []

    def get(self, path):
        if path.startswith('git/matching-refs/heads/'):
            prefix = 'refs/' + path.split('git/matching-refs/', 1)[1]
            return [{'ref': r} for r in self.refs if r.startswith(prefix)]
        return [{'number': n, 'head': {'ref': ref}} for n, ref in self.pulls]


class DispatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        with open(os.path.join(ROOT, 'workplace.json')) as fh:
            self.cfg = json.load(fh)
        self.cfg.update(state_dir=self.tmp.name, kit=ROOT)
        self.cfg['jira']['fields']['delegation_id'] = 'customfield_10001'
        self.cfg['jira_dispatch']['enabled'] = True
        with open(os.path.join(self.tmp.name, 'team.json'), 'w') as fh:
            json.dump({'session': 'devloop', 'roles': {'conductor': {'id': 'c1'}}}, fh)
        self.store = Store(self.cfg, 'dispatch')
        self.jira, self.cao, self.gh, self.alerts = FakeJira(), FakeCao(), FakeGitHub(), []

    def tick(self, dry_run=False):
        def notify(cfg, store, title, body, dry):
            self.alerts.append(body)
        return dispatch.tick(self.cfg, self.store, self.jira, self.cao, self.gh, dry_run, notify)

    def record(self, key, **data):
        os.makedirs(os.path.join(self.tmp.name, 'stories'), exist_ok=True)
        with open(os.path.join(self.tmp.name, 'stories', key + '.json'), 'w') as fh:
            json.dump(dict({'story': key, 'state': 'tasks', 'tasks': []}, **data), fh)

    def test_one_ready_story_is_handed_over_once(self):
        self.jira.add('APPAI-456')
        self.assertEqual(self.tick(), ['DISPATCHED APPAI-456'])
        self.assertEqual(self.cao.messages[0]['message'].splitlines()[0],
                         'DEVLOOP DISPATCH story=APPAI-456 project=APPAI delegation_id=100123')
        self.assertIn('DELIVERED', self.tick()[0])
        self.record('APPAI-456')
        self.assertEqual(self.tick(), ['BUSY APPAI-456'])
        self.assertEqual(len(self.cao.messages), 1)

    def test_to_do_and_the_persons_project_are_never_taken(self):
        self.jira.add('APPAI-456', status='To Do')
        self.assertIn('IDLE', self.tick()[-1])

    def test_the_second_story_waits_also_while_the_first_is_blocked(self):
        self.jira.add('APPAI-456', status='Blocked')
        self.jira.add('APPAI-457', did='100124')
        self.record('APPAI-456', state='pr', blocked={'reason': 'AFTER_MERGE'})
        self.assertEqual(self.tick(), ['BUSY APPAI-456'])
        self.assertEqual(self.jira.calls, 0)
        self.record('APPAI-456', state='merged')
        self.jira.rows[0]['status'] = 'Done'
        self.assertEqual(self.tick(), ['DISPATCHED APPAI-457'])

    def test_a_lost_answer_does_not_send_twice(self):
        self.jira.add('APPAI-456')
        self.cao.lose = True
        self.assertIn('UNCONFIRMED', self.tick()[0])
        self.cao.lose = False
        self.assertIn('the message is there', self.tick()[0])
        self.assertEqual(len(self.cao.messages), 1)

    def test_a_message_that_never_arrived_is_sent_again(self):
        self.jira.add('APPAI-456')
        self.cao.down = True
        self.assertIn('UNCONFIRMED', self.tick()[0])
        self.cao.down = False
        self.assertEqual(self.tick(), ['DISPATCHED APPAI-456'])
        self.assertEqual(Claims(self.cfg).get('APPAI-456')['attempts'], 2)

    def test_a_story_taken_back_before_delivery_is_let_go(self):
        self.jira.add('APPAI-456')
        self.cao.down = True
        self.tick()
        self.cao.down = False
        self.jira.rows[0]['status'] = 'To Do'
        self.assertIn('DROPPED APPAI-456', self.tick()[0])
        self.assertEqual(Claims(self.cfg).all(), [])

    def test_the_same_delegation_never_runs_twice(self):
        self.jira.add('APPAI-456')
        self.jira.add('APPAI-457')
        self.assertIn('IDLE', self.tick()[-1])           # two Ready Stories share it: a person decides
        self.assertIn('APPAI-456, APPAI-457 share', self.alerts[0])
        self.jira.rows[1]['status'] = 'To Do'
        self.tick()
        self.record('APPAI-456', state='merged')
        self.jira.rows[0]['status'] = 'Done'
        self.jira.rows[1]['status'] = 'Ready'
        self.assertIn('already ran as APPAI-456', self.tick()[0])
        self.assertEqual(len(self.cao.messages), 1)

    def test_a_story_without_a_delegation_id_is_left_alone(self):
        self.jira.add('APPAI-456', did='')
        self.assertIn('no Delegation ID', self.tick()[0])
        self.tick()
        self.assertEqual(len(self.alerts), 1)            # once, not every 30 seconds
        self.cfg['jira']['require_delegation'] = False
        self.assertEqual(self.tick(), ['DISPATCHED APPAI-456'])

    def test_earlier_work_on_github_is_recovered_not_repeated(self):
        self.jira.add('APPAI-45')
        self.gh.refs = ['refs/heads/story/APPAI-456-x']   # another Story with a longer number
        self.gh.pulls = [(7, 'story/APPAI-45-login')]
        self.assertIn('pull request #7', self.tick()[0])
        self.gh.pulls = []
        self.assertEqual(self.tick()[-1], 'DISPATCHED APPAI-45')

    def test_a_running_story_this_machine_does_not_know_holds_the_next(self):
        self.jira.add('APPAI-455', did='100120', status='Testing')
        self.jira.add('APPAI-456')
        self.assertIn('HELD APPAI-456', self.tick()[-1])
        self.assertEqual(len(self.alerts), 1)

    def test_a_story_given_up_here_holds_nobody_up(self):
        self.jira.add('APPAI-455', did='100120', status='Blocked')
        self.record('APPAI-455', state='abandoned')
        self.jira.add('APPAI-456')
        self.assertEqual(self.tick(), ['DISPATCHED APPAI-456'])
        self.assertEqual(self.alerts, [])

    def test_switching_off_also_keeps_back_a_claim_that_was_not_sent(self):
        self.jira.add('APPAI-456')
        self.cao.down = True
        self.assertIn('UNCONFIRMED', self.tick()[0])
        self.cao.down, self.cfg['paused'] = False, True
        self.assertIn('PAUSED APPAI-456', self.tick()[0])
        self.assertEqual(self.cao.messages, [])
        self.cfg['paused'] = False
        self.assertEqual(self.tick(), ['DISPATCHED APPAI-456'])

    def test_a_stopped_team_gets_nothing_and_is_not_started(self):
        self.jira.add('APPAI-456')
        self.cao.up = False
        self.assertIn('the conductor is not running', self.tick()[-1])
        self.assertEqual(Claims(self.cfg).all(), [])
        self.cao.up = True
        self.assertEqual(self.tick(), ['DISPATCHED APPAI-456'])

    def test_no_start_within_the_time_limit_alerts_once(self):
        self.jira.add('APPAI-456')
        self.tick()
        self.cfg['jira_dispatch']['accept_timeout_seconds'] = 0
        self.tick()
        self.tick()
        self.assertEqual(len(self.alerts), 1)
        self.assertIn('release --story APPAI-456', self.alerts[0])

    def test_disabled_or_paused_takes_nothing_new(self):
        self.jira.add('APPAI-456')
        self.cfg['jira_dispatch']['enabled'] = False
        self.assertIn('PAUSED', self.tick()[0])
        self.assertIn('WOULD dispatch APPAI-456', self.tick(dry_run=True)[-1])
        self.assertEqual((self.cao.messages, Claims(self.cfg).all()), ([], []))
        self.cfg['jira_dispatch']['enabled'], self.cfg['paused'] = True, True
        self.assertIn('PAUSED', self.tick()[0])

    def test_a_damaged_record_counts_as_an_open_story(self):
        self.jira.add('APPAI-456')
        os.makedirs(os.path.join(self.tmp.name, 'stories'))
        with open(os.path.join(self.tmp.name, 'stories', 'APPAI-450.json'), 'w') as fh:
            fh.write('{')
        self.assertEqual(self.tick(), ['BUSY APPAI-450'])

    def test_a_started_claim_cannot_be_released(self):
        self.jira.add('APPAI-456')
        self.tick()
        self.record('APPAI-456')
        claims = Claims(self.cfg)
        with claims.locked(), self.assertRaises(Refused):
            claims.drop('APPAI-456')

    def test_repeated_failures_reach_the_user(self):
        self.cfg['jira_dispatch']['poll_error_limit'] = 2
        with mock.patch.object(dispatch, 'Jira', side_effect=jira_client.JiraError(503, 'down', 90)), \
                mock.patch.object(dispatch, 'Cao'), mock.patch.object(dispatch, 'GitHubApp'), \
                mock.patch.object(dispatch.Alerts, 'raise_') as raised:
            self.assertEqual(dispatch.guarded_tick(self.cfg, self.store)[1], 90)
            raised.assert_not_called()
            dispatch.guarded_tick(self.cfg, self.store)
            raised.assert_called_once()


class SetupCheckTest(unittest.TestCase):
    def test_names_are_compared_with_the_real_project(self):
        with open(os.path.join(ROOT, 'workplace.json')) as fh:
            cfg = json.load(fh)
        cfg['jira']['fields']['delegation_id'] = 'customfield_10001'
        names = list(cfg['jira']['statuses'].values())
        jira = mock.Mock()
        jira.work_types.return_value = {'Story': names, 'Task': ['To Do', 'In Progress', 'Done']}
        jira.link_types.return_value = ['Blocks', 'Relates']
        jira.fields.return_value = {'customfield_10001': 'Delegation ID', 'customfield_7': 'Blocked Reason'}
        rows = dispatch.check_setup(cfg, jira)
        wrong = [line for ok, line in rows if not ok]
        self.assertEqual(len(wrong), 2)
        self.assertIn("no status ['Review']", wrong[0])          # Task has no Review
        self.assertIn("no work type 'Bug'", wrong[1])
        self.assertTrue(any('customfield_7' in line for _, line in rows))


class JiraClientTest(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, 'workplace.json')) as fh:
            self.cfg = json.load(fh)
        self.cfg['jira']['fields']['delegation_id'] = 'customfield_10001'
        self.client = jira_client.Jira(self.cfg)

    def issue(self, did):
        return {'key': 'APPAI-456', 'id': '200', 'fields': {
            'summary': 'x', 'status': {'name': 'Ready'}, 'issuetype': {'name': 'Story'},
            'project': {'key': 'APPAI'}, 'customfield_10001': did}}

    def test_search_reads_every_page_and_number_fields_become_ids(self):
        pages = [{'issues': [self.issue(100123.0)], 'nextPageToken': 't'}, {'issues': [self.issue(None)], 'isLast': True}]
        with mock.patch.object(self.client, 'get', side_effect=pages) as get:
            rows = self.client.ready_stories()
        self.assertEqual([r['delegation_id'] for r in rows], ['100123', ''])
        self.assertEqual(get.call_args_list[0].kwargs['jql'],
                         'project = "APPAI" AND issuetype = "Story" AND status in ("Ready") ORDER BY Rank ASC')
        self.assertEqual(get.call_args_list[1].kwargs['nextPageToken'], 't')

    def test_linked_work_takes_one_link_type_and_one_project(self):
        def link(key, kind='Relates', side='outwardIssue'):
            return {'type': {'name': kind}, side: {'key': key}}

        def get(path, **params):
            if params['fields'] == 'issuelinks':
                return {'fields': {'issuelinks': [link('APPAI-457'), link('APPAI-457', side='inwardIssue'),
                                                  link('APP-123'), link('APPAI-458', 'Blocks')]}}
            return {'fields': {'summary': 's', 'status': {'name': 'To Do'}, 'issuetype': {'name': 'Task'},
                               'labels': ['human'], 'assignee': None}}
        with mock.patch.object(self.client, 'get', side_effect=get):
            rows = self.client.linked_work('APPAI-456')
        self.assertEqual([(r['key'], r['labels']) for r in rows], [('APPAI-457', ['human'])])

    def test_the_address_follows_the_kind_of_token(self):
        self.assertEqual(self.client.base, 'https://your-site.atlassian.net')
        self.cfg['jira']['rest']['cloud_id'] = 'abc'
        self.assertEqual(jira_client.Jira(self.cfg).base, 'https://api.atlassian.com/ex/jira/abc')

    def test_a_failing_helper_says_nothing_about_its_output(self):
        self.cfg['jira']['rest']['headers_helper'] = '/bin/echo'
        with self.assertRaises(jira_client.JiraError) as got:
            jira_client.Jira(self.cfg).headers()
        self.assertIn('headers_helper failed', str(got.exception))


if __name__ == '__main__':
    unittest.main()
