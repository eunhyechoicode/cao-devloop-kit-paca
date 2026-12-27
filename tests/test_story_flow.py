"""One Story from its start to the gate with the board on: its subtasks, who moves what, stops and
the way back. Paca and GitHub are stand-ins; nothing leaves the machine."""
import contextlib
import io
import itertools
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'bin'))
import merge_gate  # noqa: E402
import story as story_cli  # noqa: E402
from shared.paca.api import Paca, PacaError  # noqa: E402
from workplace import load  # noqa: E402
from shared.story.records import Claims  # noqa: E402
from test_paca_api import (CONDUCTOR, DANA, DEVELOPER, HELPER, STATUS, TYPE, PacaCase, activity,  # noqa: E402
                           member, task, uid)
from test_paca_receiver import settings  # noqa: E402

S = 'APPAI-456'
LEE = uid(41)


def sha(n):
    return f'{n:040x}'


class StoryCase(PacaCase):
    """Runs story.py in this process against a fresh state folder."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        board, self.cfg = self.board('APPAI', 456), load(ROOT)
        with open(os.path.join(ROOT, 'workplace.json')) as fh:
            base = json.load(fh)
        self.cfg.update({k: base[k] for k in ('paca', 'paca_receiver', 'merge_policy', 'limits', 'doc_tasks')})
        self.cfg['paca'].update(board)
        self.cfg['repo'], self.cfg['owner_login'] = 'owner/repo', 'owner'
        self.cfg['state_dir'] = os.path.join(self.tmp.name, 'state')
        self.merged = False

    def run_cli(self, *args, code=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                story_cli.main(list(args), cfg=self.cfg, pull=self.pull)
                got = 0
            except SystemExit as exc:
                got = exc.code or 0
                if isinstance(got, str):
                    out.write(got)
                    got = 1
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def written(self):
        """What was written to the board since the last call: (task, its new status, whom it went to or the comment)."""
        words = {i: name for name, i in STATUS.items()}
        words.update({i: role for role, i in self.cfg['paca']['members'].items()}, **{DANA: 'Dana', LEE: 'Lee'})
        keys = {f"/tasks/{t['id']}": f"APPAI-{t['task_number']}" for t in self.server.tasks}
        out = [(keys[path], *(words[i] for value in body.values() for i in (value if isinstance(value, list) else [value])))
               if 'content' not in body else (keys[path.split('/activities')[0]], body['content']['text'])
               for _, path, body, _ in self.server.writes]
        self.server.writes.clear()
        return out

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
        return next(name for name, i in STATUS.items() if i == self.item(key)['status_id'])

    def item(self, key):
        """A task as the board has it."""
        return next(t for t in self.server.tasks if key == f"APPAI-{t['task_number']}")

    def change(self, key, **fields):
        """What a person does to a task: like every change, it raises the version."""
        self.item(key).update(fields, version=self.item(key)['version'] + 1)

    def move(self, key, status):
        self.change(key, status_id=STATUS[status])

    def add(self, key, kind='Task', who=(), status='Todo', parent=456):
        """A subtask, of the Story if nothing else is said."""
        self.server.tasks.append(task(int(key[6:]), kind, status, who, parent=parent))

    def give(self, key, *who):
        self.change(key, assignee_ids=list(who))

    def take_out(self, *keys):
        for key in keys:
            self.change(key, parent_task_id=None)

    def open(self, code=0):
        return self.st('open', '--summary', 'Login', '--branch', f'story/{S}-login', '--base-sha', sha(1), code=code)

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
        self.build()

    def build(self):
        self.add('APPAI-457')
        self.st('sync')
        self.st('planned')
        self.do_task('APPAI-457', 10)
        self.st('sync')
        self.st('pr', '--number', '7', '--head', sha(20))

    def to_gate(self, head=20):
        self.st('verify', '--head', sha(head))
        self.result('verify', 'PASS', sha(head))
        self.result('final', 'PASS', sha(head))


class AdmissionTest(StoryCase):
    def refused(self, *words):
        out = self.open(code=1)
        for word in words:
            self.assertIn(word, out)
        self.assertFalse(os.path.exists(os.path.join(self.cfg['state_dir'], 'stories', S + '.json')))
        self.assertEqual(Claims(self.cfg).all(), [])
        return out

    def test_the_refusal_says_what_is_not_as_it_has_to_be(self):
        mine, why = [CONDUCTOR], f'NOT_ADMITTED {S} '
        for story, words in (
                (('Task', 'Todo', mine), 'type=Task, only a Story starts a run'), ((None, 'Todo', mine), 'type=none'),
                (('Story', 'Refinement', mine), 'status=Refinement, not Backlog or Todo'),
                (('Story', 'In Progress', mine), 'status=In Progress'), (('Story', 'Review', mine), 'status=Review'),
                (('Story', 'Done', mine), 'status=Done'), (('Story', None, mine), 'status=none'),
                (('Story', 'Todo', [CONDUCTOR, DANA]), 'it is assigned to a person: Dana Kim'),
                (('Story', 'Todo', [CONDUCTOR, uid(77)]), f'it is assigned to a person: {uid(77)} (no member'),
                (('Story', 'Todo', [DEVELOPER]), 'it is not assigned to the conductor'),
                (('Story', 'Todo', []), 'it is not assigned to the conductor')):
            with self.subTest(story):
                self.server.tasks = [task(456, *story)]
                Claims(self.cfg).put(S, uid(556), 'delivered')   # handed over: the place is free again
                self.refused(why + words)
        self.assertEqual(self.server.writes, [])

    def test_a_story_in_backlog_or_todo_starts(self):
        for status, team in (('Backlog', [HELPER, CONDUCTOR]), ('Todo', [CONDUCTOR])):
            with self.subTest(status):
                self.setUp()
                self.server.tasks = [task(456, 'Story', status, team)]
                self.open()
                self.assertEqual((self.written(), self.item(S)['assignee_ids']), ([(S, 'In Progress')], team))
                self.assertEqual(self.record()['story_id'], uid(556))
                self.assertNotIn('delegation_id', self.record())
                self.assertIn('EXISTS', self.open(code=1))

    def test_every_blocker_has_to_be_done(self):
        self.server.tasks += [task(500, 'Bug', 'Review'), task(501, 'Task', 'Done'), task(502, 'Task', 'Todo')]
        self.server.links = [(uid(601), uid(556), 'blocks'), (uid(556), uid(602), 'blocks'),
                             (uid(602), uid(556), 'relates_to'), (uid(600), uid(556), 'blocks'),
                             (uid(99), uid(556), 'blocks')]   # the key may not read the last one
        self.refused(f'NOT_ADMITTED {S} it is blocked by APPAI-500, {uid(99)} (the key may not read it), not Done')
        self.server.tasks[1]['status_id'] = self.server.tasks[2]['status_id']
        self.refused(f'it is blocked by {uid(99)}')
        self.cfg['paca']['statuses']['done'] = ''   # which is also what the client says of that one's status
        self.refused('paca is unfinished, empty: statuses.done')
        self.cfg['paca']['statuses']['done'] = 'Done'
        self.server.links.pop()
        self.open()

    def test_every_role_is_a_service_account_of_the_project(self):
        members = self.cfg['paca']['members']
        for role, wrong, words in (('conductor', DANA, 'of the kind human'), ('filter_hard', HELPER, 'of the kind agent'),
                                   ('reviewer', uid(99), 'no member of it')):
            right, members[role] = members[role], wrong
            self.refused(f'configuration_error: paca 0: paca.members.{role} has to be', words)
            members[role] = right
        self.open()

    def test_nothing_is_recorded_when_paca_cannot_be_read(self):
        for read in ('members', 'task', 'blockers'):
            with mock.patch.object(Paca, read, side_effect=PacaError(503, 'down')):
                self.refused(f'PACA_UNREADABLE {S}: paca 503: down', 'nothing was recorded')
        self.server.instead = (503, b'down')
        self.refused(f'PACA_UNREADABLE {S}: paca 503: down')
        self.server.instead = None
        self.open()

    def test_open_takes_no_delegation(self):
        for flag in ('--delegation-id', '--story-id', '--status'):
            self.st('open', '--summary', 's', '--branch', 'b', '--base-sha', sha(1), flag, '1', code=2)

    def test_one_story_at_a_time(self):
        self.open()
        self.server.tasks.append(task(500, 'Story', 'Backlog', [CONDUCTOR]))
        args = ('open', '--story', 'APPAI-500', '--summary', 'x', '--branch', 'b', '--base-sha', sha(1))
        self.assertIn('ACTIVE ' + S, self.run_cli(*args, code=1))
        self.assertIn('REFUSED stop', self.st('close', '--result', 'abandoned', code=1))
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'given up')
        self.move(S, 'Refinement')
        self.st('close', '--result', 'abandoned')
        self.assertEqual(self.status(), 'Refinement')
        self.assertIn('EXISTS', self.open(code=1))
        self.run_cli(*args)
        self.assertEqual([claim['story'] for claim in Claims(self.cfg).all()], [S, 'APPAI-500'])

    def open_other(self, code=0):
        return self.run_cli('open', '--story', 'APPAI-500', '--summary', 'x', '--branch', 'b', '--base-sha', sha(1),
                            code=code)

    def test_a_story_that_was_handed_over_holds_the_place_until_it_is_opened_or_not_admitted(self):
        self.server.tasks.append(task(500, 'Story', 'Todo', [CONDUCTOR]))
        for state in ('sending', 'delivered'):
            Claims(self.cfg).put(S, uid(556), state)
            self.assertIn(f'REFUSED ACTIVE {S}: one Story at a time', self.open_other(code=1))
        self.move(S, 'Refinement')
        self.open(code=1)
        self.assertEqual(Claims(self.cfg).all(), [])
        self.move(S, 'Todo')
        Claims(self.cfg).put(S, uid(556), 'delivered')            # handed over again
        self.open()
        [claim] = Claims(self.cfg).all()
        self.assertEqual((claim['story'], claim['story_id'], claim['state']), (S, uid(556), 'accepted'))
        Claims(self.cfg).drop(S)                                  # it has a record: the claim stays
        self.assertEqual(Claims(self.cfg).all(), [claim])

    def test_with_a_receiver_in_use_only_a_story_that_was_handed_over_is_opened(self):
        self.cfg['paca_receiver'] = settings(self.dir, port=9890)['paca_receiver']
        claims = Claims(self.cfg)
        claims.put(S, uid(556), 'delivered', 'save')              # a notice hands nothing over
        before = claims.all()
        self.assertRegex(self.open(code=1), rf'^REFUSED NOT_HANDED_OVER {S}: .*end your turn.*skip --by WHO.*$')
        self.assertEqual((os.path.exists(story_cli.story_path(self.cfg, S)), claims.all()), (False, before))
        claims.put(S, uid(556), 'sending')                        # it can be there before CAO's answer is
        self.open()
        self.assertEqual([claim['state'] for claim in claims.all()], ['delivered', 'accepted'])

    def test_without_a_receiver_or_without_the_board_a_story_is_opened_at_once(self):
        for board, empty in ((True, {'cert_file': ''}), (False, {})):
            self.cfg['paca']['enabled'] = board
            self.cfg['paca_receiver'] = dict(settings(self.dir, port=9890)['paca_receiver'], **empty)
            self.open()
            os.remove(story_cli.story_path(self.cfg, S))
            os.remove(Claims(self.cfg).path)

    def test_a_key_that_was_taken_with_another_board_id_is_refused(self):
        Claims(self.cfg).put(S, uid(77), 'delivered')
        self.assertIn(f'REFUSED MISMATCH {S} was taken with the board id {uid(77)}, not {uid(556)}', self.open(code=1))

    def test_a_story_that_ran_under_another_key_is_not_opened_again(self):
        path = story_cli.story_path(self.cfg, 'OLD-456')
        with open(path, 'w') as fh:
            json.dump({'story': 'OLD-456', 'state': 'abandoned', 'story_id': uid(556)}, fh)
        self.assertIn('REFUSED EXISTS OLD-456', self.open(code=1))
        self.assertEqual((os.path.exists(story_cli.story_path(self.cfg, S)), Claims(self.cfg).all()), (False, []))

    def test_the_list_of_the_old_dispatcher_is_not_touched(self):
        old = os.path.join(self.cfg['state_dir'], 'dispatch', 'claims.json')
        os.makedirs(os.path.dirname(old))
        text = json.dumps([{'site': 'x', 'story': 'OLD-1', 'story_id': '10001', 'delegation_id': '9', 'state': 'delivered'}])
        with open(old, 'w') as fh:
            fh.write(text)
        self.open()                                               # nobody could finish or drop that hand-over
        self.assertEqual([claim['story'] for claim in Claims(self.cfg).all()], [S])
        with open(old) as fh:
            self.assertEqual(fh.read(), text)

    def test_a_damaged_list_starts_nothing(self):
        with open(Claims(self.cfg).path, 'w') as fh:
            fh.write('[{')
        self.assertIn('REFUSED state_corrupt:', self.open(code=1))

    def test_a_damaged_record_counts_as_an_open_story(self):
        with open(story_cli.story_path(self.cfg, 'APPAI-1'), 'w') as fh:
            fh.write('{')
        self.assertIn('REFUSED ACTIVE APPAI-1', self.open(code=1))

    def test_open_waits_for_the_list(self):
        with Claims(self.cfg).locked():
            other = threading.Thread(target=self.open)
            other.start()
            other.join(0.5)
            self.assertTrue(other.is_alive())
            self.assertFalse(os.path.exists(story_cli.story_path(self.cfg, S)))
        other.join()
        self.assertEqual(self.record()['state'], 'tasks')

    def test_wrong_settings_stop_the_start(self):
        self.cfg['clones']['task_reviewer'] = '/srv/reviewer'
        self.assertIn('clones.task_reviewer is from an older kit', self.open(code=1))


class NoBoardTest(StoryCase):
    """The kit without a board: the example settings with only the switch changed, and a Paca that nobody may call."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(ROOT, 'workplace.local.example.json')) as fh:
            self.cfg['paca'].update(json.load(fh)['paca'], enabled=False)
        for name in [name for name, value in vars(Paca).items() if callable(value)]:
            patch = mock.patch.object(Paca, name, side_effect=AssertionError(f'Paca.{name} was called'))
            patch.start()
            self.addCleanup(patch.stop)

    def other(self, cmd, *args, code=0):
        return self.run_cli(cmd, '--story', 'APPAI-500', *args, code=code)

    def test_one_story_is_merged_and_the_next_one_given_up(self):
        start = ('--summary', 'x', '--branch', 'b', '--base-sha', sha(1))
        self.open()
        self.assertIn(f'EXISTS {S}', self.open(code=1))
        self.assertIn(f'REFUSED ACTIVE {S}: one Story at a time', self.other('open', *start, code=1))
        self.st('add-task', '--task', 'APPAI-457', '--summary', 'a')
        self.assertIn('SYNC_SKIPPED', self.st('sync'))
        self.st('planned')
        self.do_task('APPAI-457', 10)
        self.assertEqual(self.next(), 'ALL_DONE')
        self.st('pr', '--number', '7', '--head', sha(20))
        self.to_gate()
        self.assertTrue(self.next().startswith('GATE'))
        with mock.patch.object(merge_gate, 'story_pull'), \
                mock.patch('shared.github.api.GitHubApp', side_effect=ConnectionError), \
                self.assertRaises(ConnectionError):
            merge_gate.fetch_and_decide(self.cfg, S)              # the settings do not stop it: it asks GitHub
        self.assertEqual(merge_gate.board_holds(self.cfg, self.record()), [])
        self.merged = True
        self.st('merged')
        self.st('result', '--tests', 'all passed')
        for step in ('field', 'comment'):
            self.st('reported', '--step', step)
        self.st('close', '--result', 'merged')
        self.assertEqual(self.next(), 'CLOSED merged')
        self.other('open', *start)
        self.other('add-task', '--task', 'APPAI-501', '--summary', 'b')
        self.other('sync')
        self.other('planned')
        self.other('task', '--task', 'APPAI-501', '--status', 'implementing', '--lane', 'hard')
        self.other('block', '--reason', 'HUMAN_DECISION', '--note', 'not wanted any more')
        self.other('close', '--result', 'abandoned')
        self.assertEqual(self.other('next').strip(), 'CLOSED abandoned')
        self.assertEqual([(claim['story'], claim['story_id'], claim['state']) for claim in Claims(self.cfg).all()],
                         [(S, None, 'accepted'), ('APPAI-500', None, 'accepted')])

    def test_a_story_that_was_handed_over_before_the_board_went_off_is_opened(self):
        Claims(self.cfg).put(S, uid(556), 'delivered')
        self.open()
        self.assertIsNone(self.record()['story_id'])

    def test_a_board_that_is_switched_on_leaves_the_story_as_it_is(self):
        self.open()
        before = self.record()
        self.cfg['paca']['enabled'] = True
        for cmd in (('sync',), ('ack', '--note', 'n'), ('close', '--result', 'merged')):
            self.assertIn(f'REFUSED {S} was opened with the board off', self.st(*cmd, code=1))
        self.assertEqual(self.record(), before)

    def test_wrong_settings_still_stop_the_start(self):
        self.cfg['clones']['task_reviewer'] = '/srv/reviewer'
        self.assertIn('clones.task_reviewer is from an older kit', self.open(code=1))
        self.assertNotIn('paca', self.open(code=1))


class LinkTest(StoryCase):
    def test_next_asks_for_a_plan_after_the_first_look_at_the_board(self):
        self.open()
        self.assertTrue(self.next().startswith('SYNC_FIRST'))
        self.st('sync')
        self.assertTrue(self.next().startswith('PLAN'))
        self.st('planned', code=1)

    def test_a_restart_in_the_middle_of_the_split_goes_on_splitting(self):
        self.open()
        self.add('APPAI-457')      # one of several, or one a person had added before
        self.st('sync')
        self.assertTrue(self.next().startswith('PLAN'))
        self.assertIn('recorded so far: APPAI-457', self.next())
        self.st('add-task', '--task', 'APPAI-458', '--summary', 'b')
        self.assertIn('REFUSED run story.py sync', self.st('planned', code=1))
        self.add('APPAI-458')
        self.st('sync')
        self.st('planned')
        self.assertTrue(self.next().startswith('NEXT APPAI-457'))

    def test_a_task_nobody_wants_any_more_can_go(self):
        self.to_pull_request()
        self.add('APPAI-458')
        self.st('sync')
        self.take_out('APPAI-457', 'APPAI-458')         # a person did it on purpose
        self.assertIn('SYNC_PROBLEMS 2', self.st('sync', code=10))
        self.assertIn('DROPPED APPAI-458', self.st('drop-task', '--task', 'APPAI-458', '--note', 'not wanted'))
        self.assertIn('stays in the record', self.st('drop-task', '--task', 'APPAI-457', '--note', 'deleted in Paca'))
        self.st('sync')
        self.assertEqual([t['key'] for t in self.record()['tasks']], ['APPAI-457'])
        self.assertTrue(self.next().startswith('VERIFY'))
        self.add('APPAI-459')
        self.st('sync')
        self.st('task', '--task', 'APPAI-459', '--status', 'fixing')        # never got through its reviews
        self.take_out('APPAI-459')
        self.st('drop-task', '--task', 'APPAI-459', '--note', 'n')
        self.st('sync')
        self.assertEqual([t['key'] for t in self.record()['tasks']], ['APPAI-457'])
        self.assertEqual(self.status(), 'In Progress')                      # nothing was verified yet
        self.st('verify', '--head', sha(20))
        self.add('APPAI-460')
        self.st('sync')
        self.st('task', '--task', 'APPAI-460', '--status', 'implementing', '--lane', 'hard')
        self.st('drop-task', '--task', 'APPAI-460', '--note', 'n')
        self.assertEqual(self.status(), 'Review')                           # its result is still to come

    def test_a_new_subtask_joins_the_list_once_and_its_assignees_say_whose_it_is(self):
        self.open()
        whose = ((457, 'Task', [], 'ai'), (458, 'Bug', [DEVELOPER], 'ai'), (459, 'Task', [HELPER], 'ai'),
                 (460, 'Task', [DANA], 'human'), (461, 'Bug', [HELPER, DANA], 'human'),
                 (462, 'Task', [uid(77)], 'human'))                         # no member any more
        for number, kind, who, _ in whose:
            self.add(f'APPAI-{number}', kind, who)
        self.add('APPAI-463', parent=457)                                   # not a direct one
        self.add('APPAI-464', parent=None)
        for number, kind in ((465, 'Story'), (466, 'Epic'), (467, None)):
            self.add(f'APPAI-{number}', kind)
        self.assertIn('NEW APPAI-460 Task owner=human summary=Title 460', self.st('sync'))
        self.assertIn('SYNCED tasks=6 new=0', self.st('sync'))
        self.assertEqual([(t['key'], t['type'], t['owner'], t['source'], t['after_merge']) for t in self.record()['tasks']],
                         [(f'APPAI-{number}', kind, owner, 'manual', False) for number, kind, _, owner in whose])
        self.assertEqual(self.written(), [(S, 'In Progress')])
        self.st('sync', '--links', 'x', code=2)

    def test_a_task_that_is_no_subtask_yet_is_found_and_the_key_is_kept(self):
        self.open()
        self.add('APPAI-457', parent=None)
        self.st('add-task', '--task', 'APPAI-457', '--summary', 'a')
        self.assertIn(f'NOT_A_SUBTASK APPAI-457 is no longer a subtask of {S}', self.st('sync', code=10))
        self.assertTrue(self.next().startswith('SYNC_FIRST'))
        self.assertIn('ALREADY_ADDED', self.st('add-task', '--task', 'APPAI-457', '--summary', 'a'))
        self.item('APPAI-457')['parent_task_id'] = uid(556)
        self.st('sync')
        self.assertTrue(self.next().startswith('PLAN'))

    def stops_until(self, word, settle):
        """sync names what is wrong and `next` goes no further, until it is settled on the board."""
        self.assertIn(word + ' ', self.st('sync', code=10))
        self.assertTrue(self.next().startswith('SYNC_FIRST'))
        settle()
        self.st('sync')
        self.assertFalse(self.next().startswith('SYNC_FIRST'))

    def test_a_subtask_of_a_person_and_a_role_at_once_stops_the_loop(self):
        self.open()
        self.cfg['paca']['members']['filter_hard'] = uid(78)                # a role that left: a person, by the rule
        self.add('APPAI-457', who=[DEVELOPER, DANA])                        # not recorded yet
        self.stops_until('ASSIGNEE_CONFLICT APPAI-457', lambda: self.give('APPAI-457', DEVELOPER))
        self.give('APPAI-457', CONDUCTOR, uid(77))                          # recorded
        self.stops_until('ASSIGNEE_CONFLICT APPAI-457', lambda: self.give('APPAI-457'))
        self.assertEqual([t['owner'] for t in self.record()['tasks']], ['ai'])
        self.give('APPAI-457', DEVELOPER, uid(78))
        self.stops_until('ASSIGNEE_CONFLICT APPAI-457', lambda: self.give('APPAI-457', uid(78)))
        self.assertEqual([t['owner'] for t in self.record()['tasks']], ['human'])

    def test_names_that_differ_only_in_case_are_other_names(self):
        self.open()
        self.server.lists['/task-types'].append({'id': uid(29), 'name': 'task'})
        self.server.lists['/task-statuses'] += [{'id': uid(18), 'name': 'IN PROGRESS'}, {'id': uid(19), 'name': 'DONE'}]
        self.add('APPAI-457', who=[DANA])
        self.add('APPAI-458')
        self.item('APPAI-457')['status_id'], self.item('APPAI-458')['task_type_id'] = uid(19), uid(29)
        self.st('sync')
        self.assertEqual([(t['key'], t['status']) for t in self.record()['tasks']], [('APPAI-457', 'todo')])
        self.item(S)['status_id'] = uid(18)
        self.assertIn(f'STATUS_CONFLICT {S} is IN PROGRESS', self.st('sync', code=10))

    def test_a_subtask_changes_hands_until_the_team_has_started_it(self):
        self.open()
        self.add('APPAI-457')
        self.st('sync')
        self.st('planned')
        self.give('APPAI-457', DANA)
        self.assertIn('CHANGED APPAI-457 owner=human', self.st('sync'))
        self.assertTrue(self.next().startswith('WAIT_HUMAN APPAI-457'))
        self.give('APPAI-457', DEVELOPER)
        self.assertIn('CHANGED APPAI-457 owner=ai', self.st('sync'))
        self.assertTrue(self.next().startswith('NEXT APPAI-457'))
        self.st('task', '--task', 'APPAI-457', '--status', 'implementing', '--lane', 'normal')
        self.give('APPAI-457', DANA)
        self.stops_until('OWNER_CHANGED APPAI-457', lambda: self.give('APPAI-457', DEVELOPER))
        self.assertEqual(self.record()['tasks'][0]['owner'], 'ai')

    def test_a_check_after_the_merge_that_goes_to_the_team_is_built_before_it(self):
        self.open()
        self.add('APPAI-457', who=[DANA])
        self.st('add-task', '--task', 'APPAI-457', '--summary', 'a', '--owner', 'human', '--after-merge')
        self.st('sync')
        self.st('planned')
        self.assertTrue(self.record()['tasks'][0]['after_merge'])           # the board does not say it, the record does
        self.assertEqual(self.next(), 'ALL_DONE')
        self.give('APPAI-457', DEVELOPER)
        self.st('sync')
        self.assertTrue(self.next().startswith('NEXT APPAI-457'))

    def test_a_task_of_the_team_that_someone_else_set_to_done_stops_the_loop(self):
        self.open()
        self.add('APPAI-457', status='Done')                                # not recorded yet
        self.stops_until('DONE_WITHOUT_REVIEW APPAI-457', lambda: self.move('APPAI-457', 'Todo'))
        self.st('task', '--task', 'APPAI-457', '--status', 'implementing', '--lane', 'normal')
        self.move('APPAI-457', 'Done')
        self.stops_until('DONE_WITHOUT_REVIEW APPAI-457', lambda: self.move('APPAI-457', 'In Progress'))
        self.assertEqual(self.record()['tasks'][0]['status'], 'implementing')

    def test_a_persons_task_follows_the_board_and_is_never_done_for_them(self):
        self.open()
        self.add('APPAI-458', who=[DANA], status='Done')             # done before the first look
        self.add('APPAI-457', who=[DANA])
        self.st('sync')
        self.st('planned')
        self.assertEqual([t['status'] for t in self.record()['tasks']], ['done', 'todo'])
        self.assertTrue(self.next().startswith('WAIT_HUMAN APPAI-457'))
        for status in ('implementing', 'review', 'filter', 'fixing', 'done', 'todo'):
            self.assertIn("is a person's task", self.st('task', '--task', 'APPAI-457', '--status', status, code=1))
        self.move('APPAI-457', 'Done')
        self.assertIn('CHANGED APPAI-457 status=done', self.st('sync'))
        self.move('APPAI-457', 'In Progress')   # reopened by the person
        self.assertIn('CHANGED APPAI-457 status=todo', self.st('sync'))

    def test_a_board_that_cannot_be_read_changes_nothing(self):
        self.open()
        self.add('APPAI-457')
        before = self.record()
        for read in ('task', 'members', 'subtasks'):
            with mock.patch.object(Paca, read, side_effect=PacaError(503, 'down')):
                self.assertIn(f'PACA_UNREADABLE {S}: paca 503: down', self.st('sync', code=1))
            self.assertEqual(self.record(), before)


class StatusTest(StoryCase):
    def test_the_story_stays_in_progress_while_tasks_are_reviewed(self):
        self.open()
        self.add('APPAI-457')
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

    def test_review_from_the_verify_on_then_the_gate(self):
        self.to_pull_request()
        self.assertTrue(self.next().startswith('VERIFY pr=7'))
        self.assertEqual(self.status(), 'In Progress')
        self.st('verify', '--head', sha(20))
        self.assertEqual(self.status(), 'Review')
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
                self.add('APPAI-460', 'Bug')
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
        self.add('APPAI-460', 'Bug')
        self.st('sync')
        self.do_task('APPAI-460', 30)
        self.st('sync')
        self.assertEqual(self.next(), f'VERIFY pr=7 head={sha(30)}')

    def test_work_a_person_adds_while_the_pull_request_is_open_joins_the_story(self):
        stop = lambda: self.st('block', '--reason', 'DEPENDENCY', '--note', 'n')
        go_on = lambda: self.st('resume', '--note', 'n')
        start = lambda: self.st('task', '--task', 'APPAI-461', '--status', 'implementing', '--lane', 'normal')

        def with_a_bug(stage='verify'):
            self.setUp()
            self.to_pull_request()
            self.st('verify', '--head', sha(20))
            if stage == 'final':
                self.result('verify', 'PASS', sha(20))
            self.add('APPAI-461', 'Bug')
            self.assertIn('NEW APPAI-461', self.st('sync'))
            self.assertTrue(self.next().startswith('NEXT APPAI-461'))

        def drop():
            self.take_out('APPAI-461')
            self.assertIn('NOT_A_SUBTASK APPAI-461', self.st('sync', code=10))
            self.st('drop-task', '--task', 'APPAI-461', '--note', 'not wanted')

        for stage, started, stopped in itertools.product(('verify', 'final'), (False, True), (False, True)):
            with self.subTest(stage=stage, started_before_the_result=started, stopped=stopped):
                with_a_bug(stage)
                if started:
                    start()
                if stopped:
                    stop()
                self.result(stage, 'PASS', sha(20))
                if stopped:
                    go_on()
                if not started:
                    self.assertEqual(self.status(), 'Review')
                    start()
                self.assertEqual(self.status(), 'In Progress')
                self.st('sync')
                self.assertTrue(self.next().startswith('NEXT APPAI-461 status=implementing'))
                if stopped:
                    stop()
                drop()
                if stopped:
                    go_on()
                self.st('sync')
                self.assertTrue(self.next().startswith('FINAL_REVIEW' if stage == 'verify' else 'GATE'))
                self.assertEqual(self.status(), 'Review')
        steps = {'start': start, 'stop': stop, 'go_on': go_on, 'drop': drop}
        for order, status in (('start ENV_FAIL drop', 'Review'), ('ENV_FAIL start drop', 'Review'),
                              ('stop go_on start drop', 'Review'), ('FAIL start drop', 'In Progress')):
            with self.subTest(order):
                with_a_bug()
                for step in order.split():
                    steps[step]() if step in steps else self.result('verify', step, sha(20))
                self.assertEqual(self.status(), status)

    def test_only_new_code_takes_a_checked_story_out_of_review(self):
        self.to_pull_request()
        self.to_gate()
        self.add('APPAI-470', who=[DANA])
        self.add('APPAI-471', 'Bug')
        self.st('sync')
        self.move('APPAI-470', 'Done')                                      # a person's: it brings no commit
        self.st('sync')
        self.assertEqual(self.status(), 'Review')
        self.cfg['paca']['enabled'] = False                                 # without the board the command says it
        self.st('task', '--task', 'APPAI-470', '--status', 'done')
        self.assertEqual(self.record()['board_status'], 'review')
        self.cfg['paca']['enabled'] = True
        self.do_task('APPAI-471', 30)
        self.assertEqual(self.status(), 'In Progress')                      # until its own verify

    def test_work_added_after_arming_is_for_a_follow_up_story(self):
        self.to_pull_request()
        self.to_gate()
        story_cli.record_armed(self.cfg, S, sha(20))
        self.add('APPAI-461', 'Bug')
        self.assertIn('LATE APPAI-461', self.st('sync'))
        self.assertEqual(len(self.record()['tasks']), 1)
        self.st('add-task', '--task', 'APPAI-462', '--summary', 'x', code=1)

    def test_a_result_for_an_older_head_is_refused(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.assertIn('STALE', self.result('verify', 'PASS', sha(19), code=1))


class StopTest(StoryCase):
    def test_each_step_comes_back_to_where_it_stopped(self):
        self.to_pull_request()
        steps = ((lambda: None, 'In Progress', 'in_progress'),
                 (lambda: self.st('verify', '--head', sha(20)), 'Review', 'review'),
                 (lambda: self.result('verify', 'PASS', sha(20)), 'Review', 'review'))
        for act, name, resume in steps:
            act()
            self.written()
            self.st('block', '--reason', 'DEPENDENCY', '--note', 'waits for APPAI-1')
            self.assertEqual(self.record()['state'], 'pr')       # pr-watch keeps watching
            self.assertTrue(self.next().startswith(f'BLOCKED reason=DEPENDENCY resume={resume} '))
            self.st('resume', '--note', 'it arrived')
            self.assertEqual((self.status(), self.written()), (name, []))
            self.st('sync')

    def test_a_second_reason_keeps_the_first_way_back(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'disk full')
        self.result('verify', 'FAIL', sha(20))                   # so the way back is not the present status
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
        self.assertIn('reason=HUMAN_DECISION resume=in_progress', self.next())

    def test_a_result_that_arrives_during_a_stop_moves_the_way_back(self):
        for verdict, then in (('PASS', 'Review'), ('FAIL', 'In Progress')):
            with self.subTest(verdict):
                self.setUp()
                self.to_pull_request()
                self.st('verify', '--head', sha(20))
                self.st('block', '--reason', 'AGENT_FAILURE', '--note', 'n')
                self.result('verify', verdict, sha(20))
                self.assertEqual(self.status(), 'Review')        # a stopped Story keeps its status
                self.st('resume', '--note', 'n')
                self.assertEqual(self.status(), then)
                self.st('sync')
        self.st('verify', '--head', sha(20))
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n')
        self.result('verify', 'FAIL', sha(20))
        self.st('close', '--result', 'abandoned')
        self.assertEqual(self.status(), 'Refinement')                            # given up: the result moves nothing

    def test_a_broken_build_machine_costs_no_round_and_needs_no_commit(self):
        self.to_pull_request()
        self.st('verify', '--head', sha(20))
        self.result('verify', 'ENV_FAIL', sha(20))
        self.assertEqual((self.status(), self.record()['pr_rounds']), ('Review', 0))
        self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'no network')
        self.st('resume', '--note', 'back')
        self.assertEqual(self.status(), 'Review')
        self.st('sync')
        self.assertTrue(self.next().startswith('VERIFY pr=7'))

    def test_the_round_limit_stops_the_story_until_a_person_allows_more(self):
        self.open()
        self.add('APPAI-457')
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
        self.assertEqual((self.status(), stop['reason'], stop['step']), ('In Progress', 'RETRY_LIMIT', 'APPAI-457:filter'))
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
        self.assertEqual((self.status(), self.record()['blocked']['reason']), ('Review', 'RETRY_LIMIT'))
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
        self.add('APPAI-460', 'Bug')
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
        self.add('APPAI-457')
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


class AskTest(StoryCase):
    """A stop that asks a person, and what answers it; and how a Story ends without a merge."""

    QUESTION = 'HUMAN_DECISION: which disk'

    def setUp(self):
        super().setUp()
        self.server.lists['/members'].append(member(LEE, 'human', 'lee', 'Lee'))
        self.open()
        self.written()

    def ask(self, who=DANA, note='which disk', code=0):
        return self.st('block', '--reason', 'HUMAN_DECISION', '--note', note, '--ask', who, code=code)

    def comment(self, author, text='The first.'):
        new = dict(activity(27, 'comment', author, 'Name', {'text': text}), id=uid(next(self.server.ids)))
        self.server.activities.setdefault(456, []).insert(0, new)
        return new['id']

    def question(self):
        return self.record()['blocked']['question']

    def on_story(self):
        return self.item(S)['assignee_ids']

    def failing(self, kind, how):
        """Paca answers so from the first write of that kind on: a `comment`, or assignees with (`add`) or
        without (`off`) a person."""
        def answer():
            _, _, body, _ = self.server.writes[-1]
            if kind == ('comment' if 'content' in body else 'add' if len(body.get('assignee_ids', '-')) > 1 else 'off'):
                self.server.instead = how
        self.server.meanwhile = answer

    def works(self):
        self.server.meanwhile, self.server.instead, self.server.lose = lambda: None, None, None

    def test_a_question_shows_on_the_story_and_the_status_stays(self):
        self.ask()
        self.assertEqual(self.written(), [(S, self.QUESTION), (S, 'Dana', 'conductor')])
        self.assertEqual((self.status(), self.on_story()), ('In Progress', [DANA, CONDUCTOR]))
        asked = self.question()
        self.assertEqual((asked['person'], asked['comment']), (DANA, self.server.activities[456][0]['id']))
        self.assertRegex(asked['at'], r'^\d{4}-\d\d-\d\dT')
        self.st('ack', '--note', 'n')
        self.assertEqual(self.written(), [])

    def test_a_stop_that_asks_nobody_writes_nothing(self):
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
        self.assertNotIn('question', self.record()['blocked'])
        self.assertNotIn('answer', self.st('resume', '--note', 'n'))
        self.assertEqual((self.written(), self.on_story()), ([], [CONDUCTOR]))

    def test_each_kind_of_answer_goes_on_with_the_conductor_alone(self):
        for name, answer, args in (('comment', lambda: self.comment(DANA), ()),
                                   ('comment', lambda: self.comment(LEE), ()),      # not only the one who was asked
                                   ('left', lambda: self.give(S, CONDUCTOR), ()),
                                   ('in chat', lambda: None, ('--answered-in-chat',))):
            with self.subTest(name):
                self.setUp()
                self.ask()
                self.written()
                made = answer()
                self.comment(DEVELOPER)                                             # the newest is none
                self.assertIn(f'answer={name}', self.st('resume', '--note', 'n', *args))
                kind = next(e for e in self.record()['history'] if e['event'] == 'resume')['answer']
                self.assertTrue(kind == f'comment {made}' if made else kind.startswith(name), kind)
                self.assertEqual(self.written(), [] if name == 'left' else [(S, 'conductor')])
                self.assertEqual((self.on_story(), self.record()['blocked']), ([CONDUCTOR], None))

    def test_what_is_no_answer(self):
        gone = uid(99)
        for name, act in (('nothing', lambda: None), ('service account', lambda: self.comment(DEVELOPER)),
                          ('the conductor', lambda: self.comment(CONDUCTOR)), ('agent', lambda: self.comment(HELPER)),
                          ('account is gone', lambda: self.comment(None)), ('left the project', lambda: self.comment(gone))):
            with self.subTest(name):
                self.setUp()
                self.comment(DANA, 'Before the question.')
                self.ask()
                self.written()
                act()
                before = self.record()
                self.assertIn(f'REFUSED {S} waits for an answer', self.st('resume', '--note', 'n', code=1))
                self.assertEqual((self.record(), self.written()), (before, []))
        self.server.instead = (503, b'down')
        self.assertIn('PACA_UNREADABLE', self.st('resume', '--note', 'n', code=1))
        self.assertEqual(self.record(), before)

    def test_only_the_word_in_chat_allows_a_merge(self):
        self.ask()
        self.comment(DANA, 'Merge it.')
        self.assertIn('REFUSED --merge-allowed', self.st('resume', '--note', 'n', '--merge-allowed', code=1))
        self.assertIsNotNone(self.record()['blocked'])
        self.st('resume', '--note', 'n', '--merge-allowed', '--answered-in-chat')

    def test_a_question_that_paca_refuses_says_so_and_is_asked_later(self):
        for kind, what, done in (('comment', f'{S} was to have the question to {DANA}', []),
                                 ('add', f'{S} was to have the assignee conductor and {DANA}', [(S, self.QUESTION)])):
            with self.subTest(kind):
                self.setUp()
                self.failing(kind, (403, b'forbidden'))
                self.assertIn(f'BOARD_REFUSED {what}: paca 403', self.ask(code=11))
                self.assertIn(f'note=which disk not_asked={what}: paca 403', self.next())
                self.server.instead = None                                  # it can be read
                self.assertIn(f'REFUSED {S} waits', self.st('resume', '--note', 'n', code=11))
                self.works()
                self.written()
                self.assertIn('REFUSED', self.st('resume', '--note', 'n', code=1))   # asks, and does not go on
                self.assertEqual(done + self.written(), [(S, self.QUESTION), (S, 'Dana', 'conductor')])
                self.assertNotIn('not_asked', self.next())

    def test_a_person_paca_does_not_take_off_is_a_stop(self):
        self.ask()
        self.comment(DANA)
        self.failing('off', (403, b'forbidden'))
        self.assertIn(f'BLOCKED {S} reason=INFRASTRUCTURE', self.st('resume', '--note', 'n', code=11))
        self.assertIn(f'note={S} was to have the assignee conductor: paca 403', self.next())
        self.works()
        self.st('resume', '--note', 'n')
        self.assertEqual(self.on_story(), [CONDUCTOR])

    def test_what_did_not_reach_paca_is_made_by_the_next_command(self):
        for kind in ('comment', 'add', 'off'):
            with self.subTest(kind):
                self.setUp()
                self.failing(kind, (503, b'down'))
                out = self.ask()
                if kind == 'off':
                    self.comment(DANA)
                    out = self.st('resume', '--note', 'n')
                self.assertIn('BOARD_BEHIND', out)
                self.works()
                self.st('ack', '--note', 'n')
                self.assertEqual(self.on_story(), [CONDUCTOR] if kind == 'off' else [DANA, CONDUCTOR])
                texts = [c['content']['text'] for c in self.server.activities[456]]
                self.assertEqual(texts.count(self.QUESTION), 1)

    def test_a_question_whose_answer_from_paca_was_lost_is_not_posted_twice(self):
        for again in (lambda: self.st('ack', '--note', 'n'), self.ask, lambda: self.st('resume', '--note', 'n', code=1)):
            self.setUp()
            old = self.comment(CONDUCTOR, self.QUESTION)              # asked once before, and answered
            self.comment(DANA)
            self.server.lose = lambda paca: None
            self.assertIn('BOARD_BEHIND', self.ask())
            self.works()
            self.server.activities[456][0]['actor_id'] = DEVELOPER    # the key may be another account's
            again()
            self.assertEqual(self.written(), [(S, self.QUESTION), (S, 'Dana', 'conductor')])
            self.assertNotIn(self.question()['comment'], (None, old))
            self.assertIn('REFUSED', self.st('resume', '--note', 'n', code=1))

    def test_only_a_new_comment_with_its_text_is_the_question(self):
        self.comment(CONDUCTOR, self.QUESTION)                        # asked once before
        self.failing('comment', (503, b'down'))
        self.ask()
        self.works()
        self.written()
        self.comment(CONDUCTOR, 'Something else.')
        self.st('ack', '--note', 'n')
        self.assertEqual(self.written()[0], (S, self.QUESTION))

    def test_a_command_that_ends_after_the_question_does_not_post_it_twice(self):
        real = Paca.add_comment

        def cut_off(*args):
            real(*args)
            raise KeyboardInterrupt
        with mock.patch.object(Paca, 'add_comment', cut_off), self.assertRaises(KeyboardInterrupt):
            self.ask()
        self.st('ack', '--note', 'n')
        self.assertEqual(self.written(), [(S, self.QUESTION), (S, 'Dana', 'conductor')])

    def still_there(self):
        """Dana answered, and Paca refused to take them off."""
        self.ask()
        self.comment(DANA)
        self.failing('off', (403, b'forbidden'))
        self.st('resume', '--note', 'n', code=11)
        self.works()
        self.written()

    def test_who_leaves_while_the_next_question_is_posted_has_not_answered_it(self):
        leave = lambda: self.on_story() == [CONDUCTOR] or self.give(S, CONDUCTOR)
        for lose, instead in ((None, None), (lambda paca: None, None), (None, (503, b'down'))):
            with self.subTest(lose=bool(lose), instead=instead):
                self.setUp()
                self.still_there()
                self.server.meanwhile = lambda: (leave(), setattr(self.server, 'instead', instead))
                self.server.lose = lose
                self.ask(note='which size')
                self.works()
                self.assertIn('REFUSED', self.st('resume', '--note', 'n', code=1))
                self.assertEqual(self.on_story(), [DANA, CONDUCTOR])
                texts = [c['content']['text'] for c in self.server.activities[456]]
                self.assertEqual(texts.count('HUMAN_DECISION: which size'), 1)

    def test_who_leaves_before_the_next_question_is_no_conflict(self):
        for who in (DANA, LEE):
            with self.subTest(who):
                self.setUp()
                self.still_there()
                self.give(S, CONDUCTOR)
                self.ask(who, 'which size')
                self.assertEqual(self.on_story(), sorted([who, CONDUCTOR]))

    def test_who_stayed_on_the_story_is_asked_again_and_answers_by_leaving(self):
        self.still_there()
        self.ask(note='which size')
        self.assertEqual(self.written(), [(S, 'HUMAN_DECISION: which size')])
        self.give(S, CONDUCTOR)
        self.assertIn('answer=left', self.st('resume', '--note', 'n'))

    def test_the_one_before_may_leave_also_when_the_next_one_could_not_be_added(self):
        for leaves in (True, False):
            with self.subTest(leaves=leaves):
                self.setUp()
                self.still_there()
                self.failing('add', (403, b'forbidden'))
                self.ask(LEE, 'which size', code=11)
                self.works()
                self.written()
                if leaves:
                    self.give(S, CONDUCTOR)
                    self.st('ack', '--note', 'n')
                    self.assertEqual(self.written(), [(S, 'conductor', 'Lee')])
                self.comment(LEE)
                self.assertNotIn('BOARD', self.st('resume', '--note', 'n'))
                self.assertEqual(self.on_story(), [CONDUCTOR])

    def test_a_person_somebody_else_added_is_taken_off_too(self):
        for end in (lambda: self.comment(DANA) and self.st('resume', '--note', 'n'),
                    lambda: self.st('resume', '--note', 'n', '--answered-in-chat'), lambda: self.st('merged'), self.give_up):
            self.setUp()
            self.build()
            self.failing('add', (403, b'forbidden'))
            self.ask(code=11)
            self.works()
            self.give(S, CONDUCTOR, DANA)
            self.merged = end != self.give_up
            end()
            self.merged = False
            self.assertEqual((self.on_story(), self.record()['blocked']), ([CONDUCTOR], None))

    def test_a_lost_answer_about_the_storys_status_is_not_forgotten(self):
        self.ask()                                                    # so its assignees count too
        self.st('resume', '--note', 'n', '--answered-in-chat')
        self.build()
        self.server.lose = lambda paca: None
        self.st('verify', '--head', sha(20))
        self.works()
        self.move(S, 'In Progress')
        self.written()
        self.assertIn("set its status to 'Review' to go on", self.st('ack', '--note', 'n', code=11))
        self.assertEqual(self.written(), [])

    def add_lost(self):
        """Dana was asked and added, and the answer to the second got lost."""
        self.failing('add', None)
        real = self.server.meanwhile
        self.server.meanwhile = lambda: (real(), 'content' in self.server.writes[-1][2]
                                         or setattr(self.server, 'lose', lambda paca: None))
        self.assertIn('BOARD_BEHIND', self.ask())
        self.works()
        self.written()

    def test_a_lost_answer_about_the_one_before_does_not_hold_the_next_question(self):
        self.add_lost()
        self.give(S, CONDUCTOR)
        self.server.instead = (503, b'down')
        self.st('resume', '--note', 'n', '--answered-in-chat')
        self.works()
        self.ask(LEE, 'which size')
        self.assertEqual(self.written(), [(S, 'HUMAN_DECISION: which size'), (S, 'conductor', 'Lee')])

    def test_a_person_added_without_an_answer_from_paca(self):
        for act, code in ((lambda: self.comment(DANA), 0), (lambda: self.give(S, CONDUCTOR), 11)):
            with self.subTest(code=code):
                self.setUp()
                self.add_lost()
                act()                                                 # to leave may also be an add that was not done
                self.st('resume', '--note', 'n', code=code)
                self.assertEqual(self.written(), [] if code else [(S, 'conductor')])
                self.st('resume', '--note', 'n', *(['--answered-in-chat'] if code else []), code=0 if code else 1)
                self.assertEqual((self.on_story(), self.written()), ([CONDUCTOR], []))

    def test_no_second_question_while_one_waits(self):
        for lost in (False, True):                                           # then only its posting was tried
            with self.subTest(lost=lost):
                self.setUp()
                self.server.lose = (lambda paca: None) if lost else None
                self.ask()
                self.works()
                before = self.record()
                for who, note in ((LEE, 'which disk'), (DANA, 'which size')):
                    out = self.ask(who, note, code=1)
                    self.assertIn(f"REFUSED {S} waits for an answer of {DANA} to '{self.QUESTION}'", out)
                    self.assertIn('--answered-in-chat', out)
                self.assertEqual(self.record(), before)
                self.ask()                                                   # the same one is no second one
                self.assertEqual(self.written(), [(S, self.QUESTION), (S, 'Dana', 'conductor')])
                self.comment(DANA)
                self.st('resume', '--note', 'n')
                self.written()
                self.ask(LEE, 'which size')
                self.assertEqual(self.written(), [(S, 'HUMAN_DECISION: which size'), (S, 'conductor', 'Lee')])
                self.assertIn('REFUSED', self.st('resume', '--note', 'n', code=1))   # that answered the first

    def lost(self, how, found, *cmd):
        """The command that finds the Story lost says so, and after it nothing is done or written any more."""
        self.server.writes.clear()
        out = self.st(*cmd, code=12)
        self.assertIn(f'{how.upper()} {S} {found}', out)
        self.assertEqual((self.record()['state'], self.record()['blocked']), ('abandoned', None))
        self.assertEqual(self.record()['ended']['how'], how)
        for args in (('sync',), ('resume', '--note', 'n'), ('verify', '--head', sha(20)), ('close', '--result', 'abandoned')):
            self.assertIn(f'REFUSED {S} is closed (abandoned {how}: {found}', self.st(*args, code=1))
        self.st('ack', '--note', 'n')
        self.assertEqual(self.server.writes, [])

    def test_a_story_a_person_took_over_or_deleted_ends_where_it_is_read(self):
        def bug():
            self.add('APPAI-458', 'Bug')
            self.st('sync')

        def merged():
            self.merged = True
            self.st('merged')
            self.merged = False
            self.st('result', '--tests', 'all pass')
            self.st('reported', '--step', 'field')
            self.st('reported', '--step', 'comment')

        def unasked():
            self.failing('comment', (503, b'down'))
            self.ask()
            self.works()

        def giving_up():
            self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n')
            self.failing('comment', (503, b'down'))
            self.st('close', '--result', 'abandoned', code=9)
            self.works()
        resume = ('resume', '--note', 'n')
        for name, before, cmd in (
                ('sync', lambda: None, ('sync',)),
                ('a write to the Story', lambda: None, ('verify', '--head', sha(20))),
                ('a write to a subtask', bug, ('task', '--task', 'APPAI-458', '--status', 'implementing', '--lane', 'hard')),
                ('the last look', merged, ('close', '--result', 'merged')),
                ('a question waits', self.ask, resume), ('a comment came too', lambda: self.ask() and self.comment(LEE), resume),
                ('answered in chat', self.ask, (*resume, '--answered-in-chat')),
                ('the question is not out', unasked, ('ack', '--note', 'n')),
                ('while it is given up', giving_up, ('ack', '--note', 'n'))):
            for who, found in (((DANA,), f'it is assigned to Dana Kim ({DANA}), no longer to the conductor'),
                               ((), 'it is assigned to nobody'), (None, 'Paca has no such task any more')):
                with self.subTest(name, found=found):
                    self.setUp()
                    self.build()
                    before()
                    if who is None:
                        self.server.tasks.remove(self.item(S))
                    else:
                        self.give(S, *who)
                    self.lost('deleted' if who is None else 'taken_over', found, *cmd)

    def test_only_a_story_that_paca_does_not_know_is_deleted(self):
        self.build()
        before = self.record()
        for answer in ((404, b'{"error_code":"PROJECT_NOT_FOUND"}'), (403, b'forbidden'), (503, b'down')):
            self.server.instead = answer
            self.assertIn('PACA_UNREADABLE', self.st('sync', code=1))
            self.assertEqual(self.record(), before)
        self.works()
        self.add('APPAI-458', 'Bug')
        self.st('sync')
        self.server.tasks.remove(self.item('APPAI-458'))              # a subtask is a stop, as before
        out = self.st('task', '--task', 'APPAI-458', '--status', 'implementing', '--lane', 'hard', code=11)
        self.assertIn('BOARD_REFUSED APPAI-458', out)

    def test_auto_merge_goes_off_when_the_story_is_lost(self):
        for how, act in (('taken_over', lambda: self.give(S, DANA)),
                         ('deleted', lambda: self.server.tasks.remove(self.item(S)))):
            with self.subTest(how):
                self.setUp()
                self.build()
                self.to_gate()
                story_cli.record_armed(self.cfg, S, sha(20))
                act()
                self.assertIn(f'DISARM run merge_gate.py --story {S} --disarm now', self.st('sync', code=12))
                self.assertIn(f'--disarm, then: CLOSED abandoned {how}', self.next())
                pull = {'number': 7, 'state': 'open', 'base': {'ref': self.cfg['base_branch']}, 'user': {'login': 'owner'},
                        'head': {'sha': sha(20)}, 'auto_merge': {'merge_method': 'squash'}}
                self.assertEqual(merge_gate.decide(self.cfg, self.record(), pull, [], [], [], [], {}, {}, {}, 'bot'),
                                 ('DENY', 'story_closed'))
                with mock.patch.object(merge_gate, 'gh_pr') as gh, contextlib.redirect_stdout(io.StringIO()):
                    self.assertTrue(merge_gate.turn_off(self.cfg, S, pull))
                self.assertIn('--disable-auto', gh.call_args.args)
                self.assertTrue(self.next().startswith(f'CLOSED abandoned {how}'))

    def test_a_take_over_counts_also_when_the_members_cannot_be_read(self):
        self.build()
        self.to_gate()
        story_cli.record_armed(self.cfg, S, sha(20))
        self.give(S, DANA)
        del self.server.lists['/members']
        out = self.st('sync', code=12)
        self.assertIn(f'TAKEN_OVER {S} it is assigned to {DANA}, no longer', out)
        self.assertIn('DISARM', out)

    GIVEN_UP = 'The team gives this Story up. HUMAN_DECISION: which disk'

    def give_up(self, code=0):
        return self.st('close', '--result', 'abandoned', code=code)

    def test_a_story_that_is_given_up_says_why_and_goes_to_refinement(self):
        for asks in (False, True):
            with self.subTest(asks=asks):
                self.setUp()
                self.ask() if asks else self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
                self.written()
                self.assertIn(f'CLOSED {S} abandoned', self.give_up())
                self.assertEqual(self.written(), [(S, self.GIVEN_UP)] + [(S, 'conductor')] * asks + [(S, 'Refinement')])
                self.assertEqual((self.on_story(), self.status()), ([CONDUCTOR], 'Refinement'))
                self.assertEqual((self.record()['blocked'], self.next()), (None, 'CLOSED abandoned'))
                self.assertIn('is closed (abandoned)', self.st('sync', code=1))

    def test_a_person_may_move_only_a_story_that_is_given_up(self):
        for lost in (False, True):                                    # the write of its status before that
            with self.subTest(lost=lost):
                self.setUp()
                self.build()
                self.server.lose = (lambda paca: None) if lost else None
                self.move(S, 'In Progress' if lost else 'Review')         # where it goes next, but not by the team
                self.assertIn('BOARD_BEHIND' if lost else 'BOARD_REFUSED',
                              self.st('verify', '--head', sha(20), code=0 if lost else 11))
                self.works()
                self.move(S, 'Refinement')
                self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n', code=11)
                self.give_up()
                self.assertEqual(self.status(), 'Refinement')

    def test_a_story_is_given_up_only_when_a_last_look_finds_it_so(self):
        back, right = lambda: self.move(S, 'In Progress'), lambda: self.move(S, 'Refinement')
        for asks, change, undo in ((False, back, right), (True, back, right),
                                   (False, lambda: self.give(S, CONDUCTOR, DANA), lambda: self.give(S, CONDUCTOR))):
            with self.subTest(asks=asks):
                self.setUp()
                self.ask() if asks else self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
                right()                                                    # by hand, so nothing is left to write but ...
                self.failing('off', (403, b'forbidden')) if asks else setattr(self.server, 'lose', lambda paca: None)
                self.give_up(code=11 if asks else 9)                       # ... taking Dana off, or the comment
                self.works()
                change()
                self.assertIn(f'BOARD_REFUSED {S}', self.give_up(code=11))
                self.assertTrue(self.next().startswith('BLOCKED'))
                undo()
                self.give_up()
                self.assertEqual((self.on_story(), self.status()), ([CONDUCTOR], 'Refinement'))
        self.setUp()
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
        right()
        self.server.meanwhile = lambda: self.give(S, DANA)                 # just before the comment
        self.assertIn(f'TAKEN_OVER {S}', self.give_up(code=12))
        self.setUp()
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
        with mock.patch.object(story_cli, 'end', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.give_up()                                                 # all is written, and there it ended
        back()
        self.assertIn(f'BOARD_REFUSED {S}', self.give_up(code=11))

    def test_giving_up_with_the_board_off_writes_nothing(self):
        self.cfg['paca']['enabled'] = False
        self.assertIn(f'CLOSED {S} abandoned', self.give_up())
        self.assertEqual((self.written(), self.next()), ([], 'CLOSED abandoned'))
        self.server.instead = (503, b'down')
        self.assertEqual(merge_gate.board_holds(self.cfg, self.record()), [])      # the gate has the same switch

    def test_giving_up_stops_at_a_write_that_paca_refuses(self):
        for kind, asks, what, done in (
                ('comment', True, 'the comment that the team gives it up', 0), ('off', True, 'the assignee conductor', 1),
                ('off', False, "the status 'Refinement'", 1)):
            with self.subTest(what):
                self.setUp()
                self.ask() if asks else self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk')
                self.written()
                self.failing(kind, (403, b'forbidden'))
                out, note = self.give_up(code=11), f'{S} was to have {what}: paca 403'
                self.assertIn(f'BOARD_REFUSED {note}', out)
                self.assertIn(f'BLOCKED {S} reason=INFRASTRUCTURE', out)
                self.assertRegex(self.next(), f'^BLOCKED reason=INFRASTRUCTURE .* note={note}')
                self.assertNotIn('not_asked', self.next())
                self.works()
                self.assertEqual(len(self.written()), done + 1)          # the last one is what was refused
                self.give_up()
                self.assertEqual([c['content']['text'] for c in self.server.activities[456]].count(self.GIVEN_UP), 1)
                self.assertEqual((self.on_story(), self.status()), ([CONDUCTOR], 'Refinement'))

    def test_giving_up_goes_on_where_it_did_not_reach_paca(self):
        for kind in ('comment', 'off'):
            for lost in (False, True):                                    # done, and only the answer is missing
                for then, code in ((('close', '--result', 'abandoned'), 0), (('ack', '--note', 'n'), 0), (('sync',), 1)):
                    with self.subTest(kind, lost=lost, then=then[0]):
                        self.setUp()
                        self.ask()
                        self.failing(kind, (503, b'down'))
                        if lost:
                            self.server.meanwhile = lambda: 'content' in self.server.writes[-1][2] and kind == 'off' \
                                or setattr(self.server, 'lose', lambda paca: None)
                        self.assertIn(f'REPORT_PENDING {S}', self.give_up(code=9))
                        self.assertRegex(self.next(), f'^CLOSE --result abandoned not_done={S} was to have')
                        self.works()
                        out = self.st(*then, code=code)
                        self.assertIn('is closed' if code else 'CLOSED' if then[0] == 'close' else 'ACK', out)
                        texts = [c['content']['text'] for c in self.server.activities[456]]
                        self.assertEqual(texts.count(self.GIVEN_UP), 1)
                        self.assertEqual((self.on_story(), self.status()), ([CONDUCTOR], 'Refinement'))
                        self.assertEqual(self.next(), 'CLOSED abandoned')

    def test_no_approval_merges_a_story_that_is_being_given_up(self):
        self.st('block', '--reason', 'HUMAN_APPROVAL', '--note', 'too large')
        self.server.instead = (503, b'down')
        self.give_up(code=9)
        self.assertEqual(self.record()['blocked']['reason'], 'HUMAN_DECISION')     # the gate holds on this one
        self.works()
        self.give_up()
        self.assertEqual(self.written()[0], (S, 'The team gives this Story up. HUMAN_APPROVAL: too large'))

    def test_a_question_waits_also_when_the_story_stops_again(self):
        self.ask()
        self.written()
        self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'disk full')
        self.assertIn('note=disk full', self.next())
        self.assertIn('REFUSED', self.st('resume', '--note', 'n', code=1))
        self.assertEqual(self.written(), [])

    def test_a_question_gets_out_when_another_write_is_refused(self):
        bug = ('task', '--task', 'APPAI-458', '--status')
        for changed, then in ((S, ('verify', '--head', sha(20))),
                              ('APPAI-458', (*bug, 'review', '--base', sha(20), '--head', sha(21)))):
            with self.subTest(changed):
                self.setUp()
                self.build()
                if changed != S:
                    self.add('APPAI-458', 'Bug')
                    self.st('sync')
                    self.st(*bug, 'implementing', '--lane', 'normal')
                self.move(changed, 'Backlog')
                self.assertIn(f'BOARD_REFUSED {changed}', self.st(*then, code=11))
                self.written()
                self.ask(code=11)
                self.assertEqual(self.written(), [(S, self.QUESTION), (S, 'Dana', 'conductor')])
                self.assertNotIn('not_asked', self.next())
                self.give(S, CONDUCTOR) if changed == S else self.comment(DANA)
                self.st('ack', '--note', 'n', code=11)                               # who left is not added again
                self.assertIn(f'BLOCKED {S} reason=HUMAN_DECISION', self.st('resume', '--note', 'n', code=11))
                self.assertEqual((self.on_story(), self.status(changed)), ([CONDUCTOR], 'Backlog'))

    # A person's Refinement --------------------------------------------------------------
    def stopped(self, *cmd):
        """A person sets the Story to Refinement, and this command finds it."""
        self.move(S, 'Refinement')
        self.written()
        out = self.st(*cmd or ('sync',), code=11)
        self.assertIn(f"BLOCKED {S} reason=REFINEMENT a person set it to 'Refinement' on the board; it goes on when a "
                      "person sets it to 'In Progress' again", out)
        self.hands_nothing_over(out)

    def hands_nothing_over(self, out):
        self.assertNotRegex(out, r' to=|(?m:^VERIFY )')

    def go_on(self, status='In Progress'):
        self.move(S, status)
        self.assertIn(f'RESUMED {S} reason=REFINEMENT', self.st('sync'))

    def test_whatever_finds_a_persons_refinement_stops_and_writes_nothing(self):
        bug = ('task', '--task', 'APPAI-458', '--status', 'implementing', '--lane', 'normal')
        for cmd, later in ((('sync',), []), (bug, [('APPAI-458', 'In Progress'), ('APPAI-458', 'developer')]),
                           (('verify', '--head', sha(20)), [(S, 'Review')]),
                           (('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk', '--ask', DANA),
                            [(S, self.QUESTION), (S, 'Dana', 'conductor')])):
            with self.subTest(cmd[0]):
                self.setUp()
                self.build()
                if cmd == bug:
                    self.add('APPAI-458', 'Bug')
                    self.st('sync')
                self.stopped(*cmd)
                before = self.record()
                self.assertTrue(self.next().startswith('BLOCKED reason=REFINEMENT'))
                for step in (('verify', '--head', sha(20)), bug if cmd == bug else ('resume', '--note', 'n')):
                    self.assertIn('REFUSED', self.st(*step, code=1))
                self.assertEqual(self.record(), before)
                self.assertIn('reason=REFINEMENT', self.st('sync'))              # still there: no conflict, no news
                self.assertEqual(self.record()['blocked'], before['blocked'])
                self.assertEqual((self.written(), self.status(), before['state']), ([], 'Refinement', 'pr'))
                self.go_on()
                self.assertEqual(self.written(), later)                               # what was recorded meanwhile

    def test_only_the_status_that_the_record_has_lets_the_story_go_on(self):
        for lost, back in ((False, 'In Progress'), (False, 'Review'), (True, 'In Progress'), (True, 'Review')):
            with self.subTest(lost=lost, back=back):                                  # the write of Review before it
                self.setUp()
                self.build()
                if lost:
                    self.server.lose = lambda paca: None
                    self.st('verify', '--head', sha(20))
                    self.works()
                self.stopped(*() if lost else ('verify', '--head', sha(20)))
                self.move(S, 'Todo')
                self.assertIn(f'STATUS_BEHIND {S} is Todo', self.st('sync', code=10))
                self.assertTrue(self.next().startswith('BLOCKED reason=REFINEMENT'))
                self.go_on(back)
                self.assertEqual((self.status(), self.record()['blocked']), ('Review', None))
                went_out = 'VERIFY_SENT' if lost else 'VERIFY'
                self.assertTrue(self.next().startswith(f'{went_out} pr=7'))

    def test_a_stopped_story_records_a_step_and_hands_nothing_over(self):
        task = ('task', '--task', 'APPAI-458', '--status')
        self.build()
        self.add('APPAI-458', 'Bug')
        self.st('sync')
        self.st(*task, 'implementing', '--lane', 'normal')
        for step, to in ((('review', '--base', sha(20), '--head', sha(21)), 'reviewer'), (('filter',), 'filter')):
            self.stopped()
            out = self.st(*task, *step)
            self.hands_nothing_over(out)
            self.assertIn(f'RECORDED {S} hand nothing over now', out)
            self.go_on()
            self.assertIn(f'NEXT APPAI-458 status={step[0]} rounds=0 lane=normal to={to} ', self.next())
            self.st('review', '--task', 'APPAI-458', '--stage', 'review', '--verdict', 'PASS', '--head', sha(21),
                    '--report', 'r')

    def test_each_of_two_stops_ends_by_its_own(self):
        for answer_first in (True, False):
            with self.subTest(answer_first=answer_first):
                self.setUp()
                self.ask()
                self.stopped()
                if not answer_first:
                    self.go_on()
                    self.assertIn('BLOCKED reason=HUMAN_DECISION', self.next())
                    self.assertIn('waits for an answer', self.st('resume', '--note', 'n', code=1))
                self.comment(DANA)
                self.assertIn('answer=comment', self.st('resume', '--note', 'n'))
                if answer_first:
                    self.assertEqual((self.next().split()[1], self.written()), ('reason=REFINEMENT', []))
                    self.assertNotIn('question', json.dumps(self.record()['blocked']))
                    self.assertIn('is stopped on the board', self.st('resume', '--note', 'n', code=1))
                    self.go_on()
                self.assertEqual((self.record()['blocked'], self.written()), (None, [(S, 'conductor')]))
        self.stopped()
        self.st('block', '--reason', 'INFRASTRUCTURE', '--note', 'disk full')
        self.assertIn('reason=REFINEMENT', self.next())
        self.go_on()
        self.assertIn('reason=INFRASTRUCTURE', self.next())
        self.st('resume', '--note', 'n')

    def test_a_stopped_story_can_be_given_up_and_is_still_stopped_after_a_merge(self):
        for why in ('HUMAN_DECISION: not wanted', 'REFINEMENT: a person set it to'):
            self.setUp()
            self.stopped()
            if why.startswith('HUMAN'):
                self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'not wanted')
            self.give_up()
            [(key, text)] = self.written()
            self.assertTrue(text.startswith(f'The team gives this Story up. {why}'), text)
            self.assertEqual((key, self.status(), self.next()), (S, 'Refinement', 'CLOSED abandoned'))
        self.setUp()
        self.build()
        self.stopped()
        self.merged = True
        self.st('merged')
        self.assertTrue(self.next().startswith('BLOCKED reason=REFINEMENT'))
        self.go_on()
        self.assertEqual(self.next(), 'REPORT result')
        self.merged = False

    def test_a_merge_ends_the_question(self):
        for left in (False, True):
            with self.subTest(left=left):
                self.setUp()
                self.build()
                self.ask()
                self.written()
                if left:
                    self.give(S, CONDUCTOR)
                self.merged = True
                self.st('merged')
                self.assertEqual((self.on_story(), self.record()['blocked']), ([CONDUCTOR], None))
                self.merged = False

    def test_only_a_person_of_the_project_is_asked(self):
        for who in (DEVELOPER, HELPER, uid(99)):
            self.assertIn(f'{who} is no human member of the project', self.ask(who, code=11))
            self.st('resume', '--note', 'n', code=11)
            self.assertEqual(self.written(), [])
        self.ask()                                                    # it was never posted: this one takes its place
        self.assertEqual(self.written(), [(S, self.QUESTION), (S, 'Dana', 'conductor')])
        self.cfg['paca']['enabled'] = False
        self.assertIn('REFUSED --ask needs the board', self.ask(code=1))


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
                           {'at': at(8), 'event': 'review', 'task': 'APPAI-457', 'stage': 'filter', 'verdict': 'FAIL'},
                           step(8, 'fixing'), step(10, 'review'), step(11, 'filter'),
                           step(12, 'done'),
                           {'at': at(20), 'event': 'merged'}]
        story_cli.write_story(self.cfg, data)
        out = self.st('stats').splitlines()
        self.assertEqual(out[0], f'STATS {S} minutes=20.0 reviews_failed=1')
        self.assertEqual(out[1], 'APPAI-457 implementing=4.0 review=3.0 filter=2.0 fixing=2.0 '
                                 'failed=filter summary=Title 457')
        self.assertEqual(out[2], 'TOTAL implementing=4.0 review=3.0 filter=2.0 fixing=2.0')


class WriteTest(StoryCase):
    """What story.py writes to the board, and what becomes of a write that fails."""

    def started(self):
        """One task under way, and everything on the board."""
        self.open()
        self.add('APPAI-457')
        self.st('sync')
        self.st('planned')
        self.st('task', '--task', 'APPAI-457', '--status', 'implementing', '--lane', 'normal')
        self.written()

    def to_review(self, code=0):
        return self.st('task', '--task', 'APPAI-457', '--status', 'review', '--base', sha(1), '--head', sha(2), code=code)

    def shows(self, status, *who):
        found = self.item('APPAI-457')
        roles = [self.cfg['paca']['members'][r] for r in who]
        self.assertEqual((self.status('APPAI-457'), found['assignee_ids']), (status, roles))

    def test_every_step_shows_with_the_role_that_has_it(self):
        self.open()
        self.assertEqual(self.written(), [(S, 'In Progress')])
        self.add('APPAI-457', who=[HELPER], status='Backlog')
        self.add('APPAI-458')
        self.st('sync')
        self.st('planned')
        self.assertEqual(self.written(), [])                                # nothing has started
        for key, lane, hard in (('APPAI-457', 'normal', ''), ('APPAI-458', 'hard', '_hard')):
            step = lambda status, *args: self.st('task', '--task', key, '--status', status, *args)
            review = lambda stage, verdict: self.st('review', '--task', key, '--stage', stage, '--verdict', verdict,
                                                    '--head', sha(2), '--report', 'r')
            self.assertEqual(step('implementing', '--lane', lane),
                             f'TASK {key} status=implementing rounds=0 to=developer{hard}\n')
            self.assertEqual(self.written(), [(key, 'In Progress'), (key, 'developer' + hard)])
            for rounds in range(3):
                step('review', '--base', sha(1), '--head', sha(2))
                lane = '_hard' if rounds == 2 else hard                     # after two fixes the hard lane looks
                self.assertEqual(self.written(), [(key, 'Review'), (key, 'reviewer' + lane)])
                review('review', 'PASS')
                step('filter')
                self.assertEqual(self.written(), [(key, 'filter' + lane)])
                review('filter', 'PASS' if rounds == 2 else 'FAIL')
                if rounds < 2:
                    step('fixing')
                    self.assertEqual(self.written(), [(key, 'In Progress'), (key, 'developer' + hard)])
            self.assertEqual(step('done'), f'TASK {key} status=done rounds=2\n')
            self.assertEqual(self.written(), [(key, 'Done')])               # it keeps the assignee it has
            self.st('sync')
        self.st('pr', '--number', '7', '--head', sha(20))
        self.st('docs', '--head', sha(20))
        self.assertEqual(self.st('verify', '--head', sha(20)), f'VERIFY pr=7 story={S} head={sha(20)}\n')
        self.assertEqual(self.written(), [(S, 'Review')])
        self.result('verify', 'FAIL', sha(20))
        self.assertEqual(self.written(), [(S, 'In Progress')])
        self.assertEqual(self.item(S)['assignee_ids'], [CONDUCTOR])

    def test_a_task_that_was_started_before_any_sync_is_written_at_the_first_one(self):
        self.open()
        self.add('APPAI-457')
        self.st('add-task', '--task', 'APPAI-457', '--summary', 'a')
        self.st('task', '--task', 'APPAI-457', '--status', 'implementing', '--lane', 'hard')
        self.shows('Todo')
        self.st('sync')
        self.shows('In Progress', 'developer_hard')

    def test_a_persons_subtask_is_never_written(self):
        self.open()
        self.add('APPAI-457')
        self.add('APPAI-458', who=[DANA])
        self.st('sync')
        self.give('APPAI-457', DANA)                                        # the team's until now
        self.st('sync')
        self.st('planned')
        self.written()
        for key in ('APPAI-457', 'APPAI-458'):
            self.move(key, 'Done')
        self.assertIn('SYNCED', self.st('sync'))
        self.st('pr', '--number', '7', '--head', sha(20))
        self.assertEqual(self.written(), [])

    def test_a_write_that_did_not_reach_paca_is_made_by_the_next_command(self):
        self.started()
        self.server.instead = (503, b'down')
        out = self.to_review()
        self.assertIn("BOARD_BEHIND APPAI-457 was to have the status 'Review': paca 503: down", out)
        self.assertIn('TASK APPAI-457 status=review', out)                  # the record has it, and the work goes on
        self.assertTrue(self.next().startswith('NEXT APPAI-457 status=review'))
        self.assertIn('BOARD_BEHIND', self.st('ack', '--note', 'n'))
        self.server.instead = None
        self.shows('In Progress', 'developer')
        self.assertNotIn('BOARD', self.st('ack', '--note', 'n'))
        self.shows('Review', 'reviewer')
        self.assertEqual(self.written(), [('APPAI-457', 'Review'), ('APPAI-457', 'reviewer')])
        self.st('ack', '--note', 'n')
        self.assertEqual(self.written(), [])

    def test_a_write_whose_answer_was_lost_is_not_made_twice(self):
        for role in ('reviewer', 'filter'):
            with self.subTest(role):
                self.setUp()
                self.started()
                self.server.lose = lambda paca: None
                self.assertIn('the outcome of this write is unknown', self.to_review())
                self.assertEqual(self.written(), [('APPAI-457', 'Review')])
                self.assertIn('was to have the assignee reviewer', self.st('ack', '--note', 'n'))
                self.assertEqual(self.written(), [('APPAI-457', 'reviewer')])
                if role == 'filter':                                        # the work goes on while Paca is away
                    self.server.instead = (503, b'down')
                    self.st('review', '--task', 'APPAI-457', '--stage', 'review', '--verdict', 'PASS',
                            '--head', sha(2), '--report', 'r')
                    self.st('task', '--task', 'APPAI-457', '--status', 'filter')
                self.server.lose = self.server.instead = None
                self.st('sync')
                self.assertEqual(self.written(), [] if role == 'reviewer' else [('APPAI-457', 'filter')])
                self.shows('Review', role)

    def test_a_write_that_was_answered_is_settled(self):
        self.to_pull_request()

        def answer_and_go(paca):
            self.server.instead = (503, b'down')
            paca.answer(200, {'success': True, 'data': {}})
        self.server.lose = answer_and_go
        self.assertNotIn('BOARD', self.st('verify', '--head', sha(20)))
        self.assertNotIn('BOARD', self.st('ack', '--note', 'n'))

    def test_only_the_second_half_of_a_hand_over_is_repeated(self):
        for error in (PacaError(0, 'away'), PacaError(502, 'away', 'unknown')):
            with self.subTest(error.outcome):
                self.setUp()
                self.started()
                with mock.patch.object(Paca, 'set_assignees', side_effect=error):
                    self.assertIn('BOARD_BEHIND APPAI-457 was to have the assignee reviewer', self.to_review())
                self.assertEqual(self.written(), [('APPAI-457', 'Review')])
                self.shows('Review', 'developer')
                self.st('ack', '--note', 'n')
                self.assertEqual(self.written(), [('APPAI-457', 'reviewer')])

    def test_a_command_that_ends_in_the_middle_of_a_write_leaves_it_to_the_next(self):
        real = Paca.set_status

        def cut_off(*args):
            real(*args)
            raise KeyboardInterrupt
        for then, left in ((('ack', '--note', 'n'), ('APPAI-457', 'reviewer')),
                           (('task', '--task', 'APPAI-457', '--status', 'fixing'), ('APPAI-457', 'In Progress'))):
            with self.subTest(then):
                self.setUp()
                self.started()
                with mock.patch.object(Paca, 'set_status', cut_off), self.assertRaises(KeyboardInterrupt):
                    self.to_review()
                self.assertEqual(self.written(), [('APPAI-457', 'Review')])
                self.st(*then)
                self.assertEqual(self.written(), [left])

    def test_a_task_a_person_changed_is_never_moved(self):
        reviewer = self.cfg['paca']['members']['reviewer']
        theirs = ((lambda: self.move('APPAI-457', 'Todo'), "has status 'Todo', assigned to Developer"),
                  (lambda: self.move('APPAI-457', 'Review'), "has status 'Review', assigned to Developer"),   # not our Review
                  (lambda: self.give('APPAI-457', DANA), "has status 'In Progress', assigned to Dana Kim"),
                  # Not the first half of ours: the status goes first.
                  (lambda: self.give('APPAI-457', reviewer), "has status 'In Progress', assigned to reviewer"))
        for away in (False, True):
            for change, found in theirs:
                with self.subTest(found, away=away):
                    self.setUp()
                    self.started()
                    if away:                                                # a repeat, not the first try
                        self.server.instead = (503, b'down')
                        self.to_review()
                        self.server.instead = None
                    change()
                    before = dict(self.item('APPAI-457'))
                    out = self.st('ack', '--note', 'n', code=11) if away else self.to_review(code=11)
                    self.assertIn("BOARD_REFUSED APPAI-457 was to have the status 'Review'", out)
                    self.assertIn(f'BLOCKED {S} reason=HUMAN_DECISION', out)
                    self.assertIn(found, self.record()['blocked']['note'])
                    self.assertIn("left it with status 'In Progress', assigned to Developer", self.record()['blocked']['note'])
                    self.assertIn('BLOCKED reason=HUMAN_DECISION resume=in_progress', self.next())
                    self.assertIn('BOARD_REFUSED', self.st('resume', '--note', 'not put right yet', code=11))
                    self.assertTrue(self.next().startswith('BLOCKED'))
                    self.assertEqual((self.item('APPAI-457'), self.written()), (before, []))
                    self.move('APPAI-457', 'In Progress')
                    self.give('APPAI-457', DEVELOPER)
                    self.assertNotIn('BOARD', self.st('resume', '--note', 'put right'))
                    self.shows('Review', 'reviewer')
                    self.st('sync')
                    self.assertTrue(self.next().startswith('NEXT APPAI-457 status=review'))

    def lost_review(self):
        """Review went through, and its answer got lost."""
        self.started()
        self.server.lose = lambda paca: None
        self.to_review()
        self.server.lose = None
        self.written()

    def test_a_task_that_is_taken_back_after_a_lost_answer_is_not_written_again(self):
        self.lost_review()
        self.move('APPAI-457', 'In Progress')                               # as the record knows it, but for the version
        note = "the last write to it has no answer, and the task was changed since; set its status to 'Review' to go on"
        self.assertIn(note, self.st('ack', '--note', 'n', code=11))
        self.assertEqual(self.record()['blocked']['reason'], 'HUMAN_DECISION')
        self.assertIn(note, self.st('resume', '--note', 'not put right yet', code=11))
        self.assertEqual(self.written(), [])
        self.move('APPAI-457', 'Review')
        self.server.lose = lambda paca: None                                # now the answer to the second write
        self.st('resume', '--note', 'put right')
        self.server.lose = None
        self.assertEqual(self.written(), [('APPAI-457', 'reviewer')])
        self.give('APPAI-457', DEVELOPER)
        reviewer = self.cfg['paca']['members']['reviewer']
        self.assertIn(f'set its assignee to reviewer ({reviewer}) alone to go on', self.st('ack', '--note', 'n', code=11))
        self.give('APPAI-457', reviewer)
        self.st('resume', '--note', 'put right')
        self.assertEqual((self.written(), self.record()['blocked']), ([], None))

    def test_an_edit_does_not_hide_a_write_that_went_through(self):
        self.lost_review()
        self.change('APPAI-457', title='New')
        self.st('ack', '--note', 'n')
        self.assertEqual(self.written(), [('APPAI-457', 'reviewer')])

    def test_the_end_of_another_stop_does_not_settle_a_lost_answer(self):
        back = lambda: self.move('APPAI-457', 'In Progress')

        def replaced():
            back()
            self.st('ack', '--note', 'n', code=11)
            self.st('block', '--reason', 'DEPENDENCY', '--note', 'waits for APPAI-1', code=11)

        def no_access():
            self.server.instead = (403, b'forbidden')
            self.assertIn('INFRASTRUCTURE', self.st('ack', '--note', 'n', code=11))
            back()
            self.server.instead = None
        for stop in (replaced, no_access):
            with self.subTest(stop.__name__):
                self.setUp()
                self.lost_review()
                stop()
                self.assertIn('BOARD_REFUSED', self.st('resume', '--note', 'it arrived', code=11))
                self.assertEqual(self.written(), [])
                self.move('APPAI-457', 'Review')
                self.st('resume', '--note', 'put right')
                self.assertEqual(self.written(), [('APPAI-457', 'reviewer')])

    def test_nothing_comes_between_the_look_and_the_write(self):
        for write, before in (('set_status', []), ('set_assignees', [('APPAI-457', 'Review')])):
            with self.subTest(write):
                self.setUp()
                self.started()
                real = getattr(Paca, write)

                def moved_first(*args):
                    self.change('APPAI-457', parent_task_id=uid(601))
                    real(*args)
                with mock.patch.object(Paca, write, moved_first):
                    self.assertIn('was changed by someone just now', self.to_review(code=11))
                self.assertIn(f'it is no longer a subtask of {S}', self.st('resume', '--note', 'n', code=11))
                self.assertEqual(self.written(), before)

    def test_a_person_who_is_faster_than_a_write_is_not_taken_for_the_team(self):
        self.started()
        self.server.meanwhile = lambda: self.move('APPAI-457', 'Review')    # so Paca answers 412
        self.assertIn('paca 412', self.to_review(code=11))
        self.server.meanwhile = lambda: None
        self.written()
        self.assertIn("it has status 'Review', assigned to Developer", self.st('resume', '--note', 'n', code=11))
        self.assertEqual(self.written(), [])

    def test_a_task_that_is_no_work_item_any_more_is_not_written(self):
        for change, words in ((dict(parent_task_id=None), f'it is no longer a subtask of {S}'),
                              (dict(parent_task_id=uid(601)), f'it is no longer a subtask of {S}'),
                              (dict(task_type_id=TYPE['Epic']), 'its type is Epic now')):
            for away in (False, True):
                with self.subTest(words, away=away):
                    self.setUp()
                    self.started()
                    if away:
                        self.server.instead = (503, b'down')
                        self.to_review()
                        self.server.instead = None
                    self.change('APPAI-457', **change)
                    self.assertIn(words, self.st('sync', code=11) if away else self.to_review(code=11))
                    self.assertEqual((self.written(), self.record()['blocked']['reason']), ([], 'HUMAN_DECISION'))
                    self.st('drop-task', '--task', 'APPAI-457', '--note', 'taken out')
                    self.st('resume', '--note', 'n')
                    self.assertEqual(self.written(), [])

    def test_a_task_of_someone_who_left_the_project_that_a_person_took_is_a_stop(self):
        self.started()
        self.give('APPAI-457', DANA)
        self.server.lists['/members'] = [m for m in self.server.lists['/members'] if m['id'] != DEVELOPER]
        self.assertIn(f"assigned to Dana Kim ({DANA}); the team left it with status 'In Progress', assigned to {DEVELOPER}",
                      self.to_review(code=11))
        self.assertEqual(self.written(), [])

    def test_a_subtask_without_a_status_cannot_start(self):
        self.open()
        self.add('APPAI-457', status=None)
        self.add('APPAI-458', who=[DANA], status=None)                      # a person's may be like that
        self.st('add-task', '--task', 'APPAI-457', '--summary', 'a')
        self.assertIn('SYNC_PROBLEMS 1', self.st('sync', code=10))
        self.assertIn('NO_STATUS APPAI-457', self.st('sync', code=10))
        self.assertTrue(self.next().startswith('SYNC_FIRST'))
        self.move('APPAI-457', 'Todo')
        self.st('sync')
        self.st('task', '--task', 'APPAI-457', '--status', 'implementing', '--lane', 'normal')
        self.shows('In Progress', 'developer')

    def test_the_stop_names_the_field_that_is_written(self):
        self.started()
        self.to_review()
        self.st('review', '--task', 'APPAI-457', '--stage', 'review', '--verdict', 'PASS', '--head', sha(2), '--report', 'r')
        self.give('APPAI-457', DANA)
        self.assertIn('BOARD_REFUSED APPAI-457 was to have the assignee filter: ',
                      self.st('task', '--task', 'APPAI-457', '--status', 'filter', code=11))

    def test_a_refused_write_stops_the_story(self):
        for answer, reason, words in (((403, b'forbidden'), 'INFRASTRUCTURE', 'paca 403: forbidden'),
                                      ((412, b'{}'), 'HUMAN_DECISION', 'paca 412: nothing was changed'),
                                      ((409, b'a blocker is open'), 'INFRASTRUCTURE', 'paca 409: a blocker is open')):
            for write, what in (('set_status', "the status 'Review'"), ('set_assignees', 'the assignee reviewer')):
                with self.subTest(answer, write=write):
                    self.setUp()
                    self.started()
                    real = getattr(Paca, write)

                    def refuse(*args):
                        self.answer_writes_with(*answer)
                        real(*args)
                    with mock.patch.object(Paca, write, refuse):
                        out = self.to_review(code=11)
                    self.assertIn(f'BOARD_REFUSED APPAI-457 was to have {what}: {words}', out)
                    self.assertEqual(self.record()['blocked']['reason'], reason)
                    self.assertEqual(self.record()['tasks'][0]['status'], 'review')
                    self.server.instead, self.server.meanwhile = None, lambda: None
                    self.st('resume', '--note', 'settled')
                    self.shows('Review', 'reviewer')

    def refuse(self, step, write='set_status', status=403):
        """Paca refuses this kind of write in that step, and would take it afterwards."""
        real = getattr(Paca, write)

        def refused(*args):
            self.answer_writes_with(status, b'refused')
            real(*args)
        with mock.patch.object(Paca, write, refused):
            step(code=11)
        self.server.instead, self.server.meanwhile = None, lambda: None
        self.written()

    def not_the_teams(self, status=403):
        """Paca refused the first write to a subtask in Refinement with an account that the kit does not know."""
        self.open()
        self.add('APPAI-457', who=[HELPER], status='Refinement')
        self.st('sync')
        self.st('planned')
        self.refuse(lambda code: self.st('task', '--task', 'APPAI-457', '--status', 'implementing', '--lane', 'normal',
                                         code=code), status=status)

    def put_right(self, **other):
        self.change('APPAI-457', **{'status_id': STATUS['Todo'], 'assignee_ids': [], **other})

    def conflict(self, words, cmd='resume'):
        """That command stops the Story with these words and writes nothing."""
        before = dict(self.item('APPAI-457'))
        self.assertIn(words, self.st(cmd, *([] if cmd == 'sync' else ['--note', 'n']), code=11))
        self.assertEqual((self.item('APPAI-457'), self.written()), (before, []))

    def test_only_the_repair_is_taken_after_a_refusal(self):
        for other, words in ((dict(assignee_ids=[DANA]), "'Todo', assigned to Dana Kim"),
                             (dict(assignee_ids=[DANA, DEVELOPER]), "'Todo', assigned to Dana Kim"),
                             (dict(status_id=STATUS['Done']), "'Done', assigned to nobody"),
                             (dict(status_id=None), "'', assigned to nobody"),
                             (dict(parent_task_id=None), f'it is no longer a subtask of {S}'),
                             (dict(task_type_id=TYPE['Epic']), 'its type is Epic now')):
            with self.subTest(words):
                self.setUp()
                self.not_the_teams()
                was = dict(self.item('APPAI-457'))
                self.put_right(**other)
                self.conflict(words)
                self.assertEqual(self.record()['blocked']['reason'], 'HUMAN_DECISION')
                self.put_right(parent_task_id=was['parent_task_id'], task_type_id=was['task_type_id'])
                self.st('resume', '--note', 'put right')
                self.shows('In Progress', 'developer')

    def test_a_subtask_of_the_team_that_is_changed_after_a_refusal_is_a_conflict(self):
        for write, status in (('set_status', 'In Progress'), ('set_assignees', 'Review')):
            for change in (lambda: self.move('APPAI-457', 'Backlog'), lambda: self.give('APPAI-457')):
                with self.subTest(write):
                    self.setUp()
                    self.started()
                    self.refuse(self.to_review, write)
                    self.server.instead = (503, b'down')
                    stop = self.record()['blocked']
                    self.assertIn('PACA_UNREADABLE', self.st('resume', '--note', 'n', code=1))
                    self.assertEqual(self.record()['blocked'], stop)
                    self.server.instead = None
                    change()
                    for cmd in ('ack', 'sync', 'resume'):
                        self.conflict(f"the team left it with status '{status}', assigned to Developer", cmd)

    def test_without_a_403_nothing_is_a_repair(self):
        self.not_the_teams(status=429)
        self.put_right()
        self.conflict("the team left it with status 'Refinement', assigned to helper")

    def test_a_lost_answer_after_a_refusal_is_one(self):
        for first, words in ((self.put_right, 'the last write to it has no answer'),
                             (lambda: None, "the team left it with status 'Refinement', assigned to helper")):
            with self.subTest(words):
                self.setUp()
                self.not_the_teams()
                first()
                self.server.lose = lambda paca: None
                self.assertIn('the outcome of this write is unknown', self.st('resume', '--note', 'n'))
                self.server.lose = None
                self.written()
                self.put_right()
                self.conflict(words, 'ack')
                self.conflict(words)

    def test_a_repair_while_a_person_has_the_story_stopped(self):
        for resume_first, moved in ((False, False), (True, False), (True, True)):
            with self.subTest(resume_first=resume_first, moved=moved):
                self.setUp()
                self.not_the_teams()
                self.move(S, 'Refinement')
                self.st('sync', code=11)
                self.put_right()
                if resume_first:
                    self.st('resume', '--note', 'n')
                if moved:
                    self.move('APPAI-457', 'Backlog')
                self.move(S, 'In Progress')
                self.assertEqual(self.written(), [])
                if resume_first and not moved:
                    self.st('sync')
                else:
                    self.conflict('the team left it with', 'sync')
                    self.conflict('the team left it with') if moved else self.st('resume', '--note', 'n')
                if not moved:
                    self.shows('In Progress', 'developer')

    def test_a_repair_does_not_hide_what_happened_to_the_story(self):
        for change, code, words in ((lambda: self.give(S, DANA), 12, 'TAKEN_OVER'),
                                    (lambda: self.move(S, 'Refinement'), 11, 'reason=REFINEMENT')):
            with self.subTest(words):
                self.setUp()
                self.not_the_teams()
                self.put_right()
                change()
                self.assertIn(words, self.st('resume', '--note', 'n', code=code))
                self.assertEqual(self.written(), [])

    def test_a_refused_subtask_that_is_deleted_and_dropped_holds_nothing_up(self):
        self.started()
        self.to_review()
        for stage in ('review', 'filter'):
            if stage == 'filter':
                self.st('task', '--task', 'APPAI-457', '--status', stage)
            self.st('review', '--task', 'APPAI-457', '--stage', stage, '--verdict', 'PASS', '--head', sha(2),
                    '--report', 'r')
        self.refuse(lambda code: self.st('task', '--task', 'APPAI-457', '--status', 'done', code=code))
        self.server.tasks.remove(self.item('APPAI-457'))
        self.assertIn('PACA_UNREADABLE', self.st('resume', '--note', 'n', code=1))
        self.st('drop-task', '--task', 'APPAI-457', '--note', 'deleted')
        self.st('resume', '--note', 'n')

    def test_with_the_board_off_resume_does_not_look_for_a_repair(self):
        self.not_the_teams()
        self.cfg['paca']['enabled'] = False
        self.server.seen.clear()
        self.st('resume', '--note', 'n')
        self.assertEqual(self.server.seen, [])

    def test_a_refused_write_does_not_replace_a_stop_that_is_there(self):
        self.started()
        self.st('block', '--reason', 'DEPENDENCY', '--note', 'waits for APPAI-1')
        self.move('APPAI-457', 'Todo')
        self.assertIn('BOARD_REFUSED', self.to_review(code=11))
        self.assertEqual(self.record()['blocked']['note'], 'waits for APPAI-1')
        self.assertIn('BOARD_REFUSED', self.st('resume', '--note', 'it arrived', code=11))
        self.assertEqual(self.record()['blocked']['reason'], 'HUMAN_DECISION')

    def test_the_subtasks_of_a_story_that_is_given_up_are_left_as_they_are(self):
        self.started()
        self.move('APPAI-457', 'Todo')
        self.to_review(code=11)
        out = self.st('sync', code=11)
        self.assertEqual((out.count('BOARD_REFUSED'), 'SYNCED' in out), (1, False))
        self.assertNotIn('BOARD', self.st('close', '--result', 'abandoned'))
        self.assertEqual({key for key, *_ in self.written()}, {S})
        self.assertEqual((self.status('APPAI-457'), self.next()), ('Todo', 'CLOSED abandoned'))

    def test_sync_first_writes_what_is_missing_and_then_compares(self):
        self.server.meanwhile = lambda: setattr(self.server, 'instead', (503, b'down'))
        self.assertIn(f"BOARD_BEHIND {S} was to have the status 'In Progress'", self.open())
        self.assertIn('BOARD_BEHIND', self.st('sync', code=1))              # it cannot look either
        self.server.instead, self.server.meanwhile = None, lambda: None
        self.assertEqual(self.status(), 'Todo')
        self.assertIn('SYNCED tasks=0', self.st('sync'))
        self.assertEqual(self.status(), 'In Progress')

    def test_what_a_person_moved_back_is_named_and_left_alone(self):
        self.to_pull_request()
        self.to_gate()
        self.written()
        self.move('APPAI-457', 'Todo')
        self.move(S, 'In Progress')
        out = self.st('sync', code=10)
        self.assertIn('NOT_DONE_ON_BOARD APPAI-457', out)
        self.assertIn(f'STATUS_BEHIND {S} is In Progress on the board, the record says Review', out)
        self.assertEqual(self.written(), [])

    def test_a_task_that_left_the_story_is_not_written(self):
        self.started()
        self.server.instead = (503, b'down')
        self.to_review()
        for stage in ('review', 'filter'):
            self.st('review', '--task', 'APPAI-457', '--stage', stage, '--verdict', 'PASS', '--head', sha(2), '--report', 'r')
        self.st('task', '--task', 'APPAI-457', '--status', 'done')
        self.st('drop-task', '--task', 'APPAI-457', '--note', 'deleted in Paca')
        self.server.instead = None
        self.server.tasks.pop()
        self.st('sync')
        self.assertEqual(self.written(), [])

    def test_a_status_with_no_way_back_is_for_a_person(self):
        self.to_pull_request()
        self.move(S, 'Done')
        self.assertIn('STATUS_CONFLICT', self.st('sync', code=10))
        del self.item(S)['status_id']
        self.assertIn(f'STATUS_CONFLICT {S} is without a status', self.st('sync', code=10))

    def test_new_records_after_the_review_leave_the_story_in_review(self):
        self.to_pull_request()
        self.to_gate()
        self.assertEqual(self.status(), 'Review')
        self.written()
        self.st('docs', '--head', sha(21))
        self.st('verify', '--head', sha(21))
        self.assertEqual((self.status(), self.written()), ('Review', []))


class KeepTest(StoryCase):
    """A person's change that stopped the Story stays, on their word."""
    started, to_review, shows = WriteTest.started, WriteTest.to_review, WriteTest.shows
    refuse, comment, K = WriteTest.refuse, AskTest.comment, 'APPAI-457'

    def keep(self, key, word='chat', *more, code=0):
        return self.st('resume', '--note', 'n', '--keep', key, word, *more, code=code)

    def changed(self, **fields):
        """The subtask goes to the reviewer, and a person has changed it: the Story stops."""
        self.started()
        self.change(self.K, **fields or {'status_id': STATUS['Backlog']})
        self.to_review(code=11)
        self.written()

    def story_changed(self, status='Todo', **fields):
        self.to_pull_request()
        self.change(S, **{'status_id': STATUS[status], **fields})
        self.st('verify', '--head', sha(20), code=11)
        self.written()

    def stays(self, key, *words):
        """This cannot stay: one line says why, and nothing changes in the record or on the board."""
        before, item = self.record(), dict(self.item(key))
        out = self.keep(key, code=1)
        for text in words:
            self.assertIn(text, out)
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        self.assertEqual((self.record(), self.item(key), self.written()), (before, item, []))

    def test_a_subtasks_status_stays_until_the_next_step(self):
        self.changed()
        self.assertIn(f"KEPT {self.K} status='Backlog' word=the user in chat", self.keep(self.K))
        self.assertEqual(self.written(), [(self.K, 'reviewer')])                   # the other field goes on
        kept = self.record()['tasks'][0]['board']['kept']
        self.assertEqual((kept['status'], kept['word']), ('Backlog', 'the user in chat'))
        [event] = [e for e in self.record()['history'] if e['event'] == 'keep']
        self.assertEqual([event[k] for k in ('task', 'field', 'value', 'word')],
                         [self.K, 'status', 'Backlog', kept['word']])
        self.assertIn('SYNCED', self.st('sync'))
        self.assertTrue(self.next().startswith(f'NEXT {self.K} status=review'))
        self.st('review', '--task', self.K, '--stage', 'review', '--verdict', 'PASS', '--head', sha(2), '--report', 'r')
        self.assertEqual(self.written(), [])
        self.st('task', '--task', self.K, '--status', 'filter')
        self.assertEqual(self.written(), [(self.K, 'Review'), (self.K, 'filter')])
        self.assertNotIn('kept', self.record()['tasks'][0]['board'])

    def test_the_storys_status_stays_until_its_own_changes_and_the_gate_waits(self):
        holds = lambda: merge_gate.board_holds(self.cfg, self.record())
        for verdict in ('FAIL', 'PASS'):
            with self.subTest(verdict):
                self.setUp()
                self.story_changed()
                self.keep(S)
                self.assertIn('SYNCED', self.st('sync'))
                self.assertEqual((self.written(), self.status(), holds()), ([], 'Todo', [f'board:STATUS_BEHIND:{S}']))
                self.move(S, 'Backlog')
                self.assertIn(f'STATUS_BEHIND {S} is Backlog', self.st('sync', code=10))
                self.move(S, 'Todo')
                self.st('sync')
                self.st('verify', '--head', sha(20))
                self.result('verify', verdict, sha(20))
                if verdict == 'FAIL':
                    self.assertEqual(self.written(), [(S, 'In Progress')])
                    continue
                self.result('final', 'PASS', sha(20))
                self.assertEqual((self.written(), holds()), ([], [f'board:STATUS_BEHIND:{S}']))
                self.move(S, 'Review')                                             # what the gate waits for
                self.st('sync')
                self.assertEqual(holds(), [])
                self.merged = True
                self.st('merged')
                self.st('result', '--tests', 'ok')
                for step in ('field', 'comment'):
                    self.st('reported', '--step', step)
                self.assertEqual(self.written(), [(S, 'Done')])
                self.merged = False

    def test_a_kept_status_that_is_due_next_does_not_hold_the_step_after(self):
        self.to_pull_request()
        self.server.lose = lambda paca: None
        self.st('verify', '--head', sha(20))
        self.server.lose = None
        self.move(S, 'In Progress')                                                # Review taken back
        self.assertIn('has no answer', self.st('ack', '--note', 'n', code=11))
        self.assertIn('has no answer', self.st('resume', '--note', 'n', code=11))  # without a word as before
        self.written()
        self.keep(S)
        self.st('sync')
        self.st('verify', '--head', sha(20))
        self.result('verify', 'FAIL', sha(20))
        self.assertEqual(self.written(), [])                                       # it is In Progress already
        self.st('verify', '--head', sha(20))
        self.assertEqual(self.written(), [(S, 'Review')])

    def test_a_step_that_was_recorded_during_the_stop_does_not_end_it_at_once(self):
        for refinement in (True, False):
            self.setUp()
            self.story_changed()
            self.result('verify', 'FAIL', sha(20), code=11)
            if refinement:
                self.move(S, 'Refinement')
                self.st('sync', code=11)
                self.move(S, 'Todo')
            self.keep(S)
            self.st('sync')
            self.assertEqual((self.written(), self.status(), self.record()['blocked']), ([], 'Todo', None))
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'not wanted')
        self.st('close', '--result', 'abandoned')
        self.assertEqual(self.status(), 'Refinement')

    def test_the_word_is_a_comment_of_a_person_after_the_question(self):
        for key in (self.K, S):
            with self.subTest(key):
                self.setUp()
                self.server.lists['/members'].append(member(LEE, 'human', 'lee', 'Lee'))
                self.changed() if key == self.K else self.story_changed()
                early = self.comment(DANA)
                self.assertIn('answers no question', self.keep(key, early, code=1))
                self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'does it stay', '--ask', DANA, code=11)
                # What answers the question is not yet a word in chat.
                for answer in (lambda: None, lambda: self.give(S, CONDUCTOR), lambda: self.comment(LEE)):
                    answer()
                    for no in ('chat', ''):
                        self.assertIn("--keep needs the person's word", self.keep(key, no, code=1))
                word, other = self.comment(DANA), self.comment(DEVELOPER)
                self.comment(LEE)
                for no in (early, other, uid(999)):
                    self.assertIn('none by a human member', self.keep(key, no, '--answered-in-chat', code=1))
                self.assertIn(f'word=comment {word} of Name ({DANA})', self.keep(key, word))
                self.assertIsNone(self.record()['blocked'])
                self.assertEqual(self.item(S)['assignee_ids'], [CONDUCTOR])
                self.assertEqual(self.status(key), 'Backlog' if key == self.K else 'Todo')
        self.setUp()
        self.changed()
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'does it stay', '--ask', DANA, code=11)
        word = self.comment(DANA)
        self.move(self.K, 'Todo')
        self.assertIn('NOT_KEPT', self.keep(self.K, word, code=11))
        self.assertIn('answers no question', self.keep(self.K, word, code=1))      # it was about Backlog
        self.assertIn("--keep needs the person's word", self.keep(self.K, '', code=1))
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'and Todo', '--ask', DANA, code=11)
        self.assertIn('word=the user in chat', self.keep(self.K, 'chat', '--answered-in-chat'))

    def test_the_question_itself_is_no_change_of_the_story(self):
        write = Paca.set_assignees

        def lost(paca, *args):
            write(paca, *args)
            raise PacaError(502, 'away', 'unknown')

        for how in (write, lost, PacaError(502, 'away', 'unknown'), PacaError(403, 'no')):
            for start in ([CONDUCTOR], [CONDUCTOR, DEVELOPER]):
                for answer in ('comment', 'chat'):
                    with self.subTest(how=how, start=start, answer=answer):
                        self.setUp()
                        self.give(S, *start)
                        self.story_changed()
                        with mock.patch.object(Paca, 'set_assignees', autospec=True, side_effect=how):
                            self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'does it stay', '--ask', DANA,
                                    code=0 if 'unknown' in str(how) or how is lost else 11)
                        word = [self.comment(DANA)] if answer == 'comment' else ['chat', '--answered-in-chat']
                        self.assertIn(f"KEPT {S} status='Todo' word=", self.keep(S, *word))
                        self.assertEqual((self.item(S)['assignee_ids'], self.status()), ([CONDUCTOR], 'Todo'))

    def test_a_change_after_the_question_is_one(self):
        self.story_changed(assignee_ids=[CONDUCTOR, DEVELOPER])
        self.give(S, CONDUCTOR)                                                    # an account that the stop found
        self.assertIn('NOT_KEPT', self.keep(S, code=11))
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'does it stay', '--ask', DANA, code=11)
        word = self.comment(DANA)
        self.give(S, CONDUCTOR, DANA, DEVELOPER)
        self.assertIn('cannot stay like this', self.keep(S, word, code=1))
        self.give(S, CONDUCTOR, DANA)
        self.move(S, 'Backlog')
        self.assertIn("it has status 'Backlog'", self.keep(S, word, code=11))
        self.assertIn("KEPT APPAI-456 status='Backlog'", self.keep(S))             # Dana is off it again since

    def test_what_cannot_stay(self):
        for fields, *words in (
                (dict(status_id=STATUS['Done']), 'Done comes from the review and the filter of its commit; give'),
                (dict(status_id=None), 'it has no status; give it one'),
                (dict(parent_task_id=None), f'it is no longer a subtask of {S}; undo that', 'drop-task'),
                (dict(task_type_id=TYPE['Epic']), 'its type is Epic now', 'drop-task'),
                (dict(assignee_ids=[DANA, DEVELOPER]), 'person and to a role at once; set its assignees to Developer'),
                (dict(assignee_ids=[DANA], status_id=STATUS['Done']), 'and Done again when it is their task'),
                (dict(assignee_ids=[DANA], status_id=None), 'it has no status; give it one'),
                (dict(assignee_ids=[DANA, LEE]), 'only one person alone on an unfinished subtask can stay; set its'),
                (dict(assignee_ids=[uid(49)]), 'other assignees'),                 # no member
                (dict(assignee_ids=[HELPER]), 'other assignees'),
                (dict(assignee_ids=[CONDUCTOR]), 'other assignees'),
                (dict(assignee_ids=[], status_id=STATUS['Todo']), 'other assignees')):
            with self.subTest(fields):
                self.setUp()
                self.server.lists['/members'].append(member(LEE, 'human', 'lee', 'Lee'))
                self.changed(**fields)
                self.stays(self.K, *words)
        for fields, words in ((dict(status='Done'), 'Done comes from the merge; give it another status'),
                              (dict(assignee_ids=[CONDUCTOR, DANA]), 'set its assignees to Conductor')):
            with self.subTest(words):
                self.setUp()
                self.story_changed(**fields)
                self.stays(S, words)

    def test_an_account_that_is_taken_off_the_story_is_no_status(self):
        self.give(S, CONDUCTOR, DEVELOPER)                                         # it starts like that
        self.story_changed(assignee_ids=[CONDUCTOR])
        for status in ('Todo', 'In Progress'):                                     # the second one: only the account
            self.move(S, status)
            self.stays(S, f'other assignees, and only one person alone on an unfinished subtask can stay; set its '
                          f'assignees to Conductor ({CONDUCTOR}), Developer')

    def test_the_end_of_a_subtasks_work_has_to_show(self):
        self.started()
        self.to_review()
        self.st('review', '--task', self.K, '--stage', 'review', '--verdict', 'PASS', '--head', sha(2), '--report', 'r')
        self.st('task', '--task', self.K, '--status', 'filter')
        self.st('review', '--task', self.K, '--stage', 'filter', '--verdict', 'PASS', '--head', sha(2), '--report', 'r')
        self.give(self.K, DANA)
        self.st('task', '--task', self.K, '--status', 'done', code=11)
        self.written()
        self.stays(self.K, 'only one person alone on an unfinished subtask can stay')
        self.give(self.K, self.cfg['paca']['members']['filter'])
        self.move(self.K, 'Backlog')
        self.stays(self.K, "its work is done, and the board has to say so; set it to 'Review' again")
        self.move(self.K, 'Done')                                                  # with both verdicts it may
        self.assertIn('NOT_KEPT', self.keep(self.K, code=11))
        self.keep(self.K)
        self.assertEqual((self.written(), self.status(self.K)), ([], 'Done'))
        self.assertIn('SYNCED', self.st('sync'))

    def test_a_story_that_is_taken_over_or_stopped_is_that(self):
        for change, code, words in ((lambda: self.give(S, DANA), 12, 'TAKEN_OVER'),
                                    (lambda: self.move(S, 'Refinement'), 11, f'BLOCKED {S} reason=REFINEMENT')):
            with self.subTest(words):
                self.setUp()
                self.changed()
                change()
                out = self.keep(self.K, code=code)
                self.assertIn(words, out)
                self.assertEqual(('KEPT' in out, self.written()), (False, []))
        self.assertIn('KEPT', self.keep(self.K))                                   # the stop under it is there still
        self.move(S, 'In Progress')
        self.st('sync')
        self.assertEqual((self.written(), self.status(self.K)), ([(self.K, 'reviewer')], 'Backlog'))

    def test_the_storys_own_status_under_a_refinement(self):
        self.story_changed()
        self.move(S, 'Refinement')
        self.st('sync', code=11)
        self.stays(S, 'a Story in Refinement is stopped; story.py sync ends that')
        self.move(S, 'Todo')
        self.keep(S)
        self.assertIn(f'RESUMED {S} reason=REFINEMENT', self.st('sync'))
        self.assertEqual((self.written(), self.status(), self.record()['blocked']), ([], 'Todo', None))

    def test_only_what_the_stop_found_stays(self):
        self.changed()
        self.move(self.K, 'Todo')
        out = self.keep(self.K, code=11)
        self.assertIn(f"NOT_KEPT {self.K} was changed again since the Story stopped", out)
        self.assertIn("it has status 'Todo'", self.record()['blocked']['note'])
        self.assertEqual((self.written(), 'KEPT ' in out.replace('NOT_KEPT ', '')), ([], False))
        self.keep(self.K)
        self.assertEqual((self.written(), self.status(self.K)), ([(self.K, 'reviewer')], 'Todo'))
        self.st('review', '--task', self.K, '--stage', 'review', '--verdict', 'PASS', '--head', sha(2), '--report', 'r')
        self.move(self.K, 'Backlog')                                               # after it was kept: as ever
        self.assertIn("the team left it with status 'Todo'",
                      self.st('task', '--task', self.K, '--status', 'filter', code=11))
        self.move(self.K, 'Todo')
        self.stays(self.K, 'as the team left it: run story.py resume without --keep')

    def test_without_such_a_stop_nothing_is_kept(self):
        self.started()
        self.assertIn('is not blocked', self.keep(self.K, code=1))
        self.refuse(self.to_review)                                                # no change of a person
        self.move(self.K, 'Backlog')
        self.assertIn(f'is not stopped over a change of {self.K}', self.keep(self.K, code=1))
        self.assertIn('BOARD_REFUSED', self.st('resume', '--note', 'n', code=11))
        self.assertIn(f'is not stopped over a change of {S}', self.keep(S, code=1))
        self.keep(self.K)
        self.assertEqual(self.written(), [(self.K, 'reviewer')])
        self.assertNotIn('refused', self.record()['tasks'][0]['board'])

    def test_an_assignee_without_an_answer_is_settled_first(self):
        self.started()
        with mock.patch.object(Paca, 'set_assignees', side_effect=PacaError(502, 'away', 'unknown')):
            self.to_review()
        self.move(self.K, 'Backlog')
        self.st('ack', '--note', 'n', code=11)
        self.written()
        reviewer = self.cfg['paca']['members']['reviewer']
        self.stays(self.K, f'set its assignees to reviewer ({reviewer})')
        self.give(self.K, reviewer)
        self.assertIn('NOT_KEPT', self.keep(self.K, code=11))
        self.keep(self.K)
        self.assertEqual(self.written(), [])

    def verdict(self, stage, verdict):
        return self.st('review', '--task', self.K, '--stage', stage, '--verdict', verdict, '--head', sha(2),
                       '--report', 'r')

    def taken_at(self, status):
        """Dana takes the subtask while it is in the step before `status`, and the write of that one finds it."""
        self.started()
        if status != 'review':
            self.to_review()
            self.verdict('review', 'PASS' if status == 'filter' else 'FAIL')
        self.give(self.K, DANA)
        self.st(*('task', '--task', self.K, '--status', status),
                *(('--base', sha(1), '--head', sha(2)) if status == 'review' else ()), code=11)
        self.written()

    def test_a_subtask_that_a_person_took_is_theirs(self):
        for status, stage in (('review', 'review'), ('filter', 'filter'), ('fixing', None)):
            with self.subTest(status):
                self.setUp()
                self.taken_at(status)
                [before], board = self.record()['tasks'], dict(self.item(self.K))
                self.assertIn(f'KEPT {self.K} owner=human assigned to Dana Kim ({DANA}) word=the user in chat',
                              self.keep(self.K))
                [task] = self.record()['tasks']
                self.assertEqual(task['board'].pop('taken')['word'], 'the user in chat')
                self.assertEqual(task, dict(before, owner='human', after_merge=False, status='todo', board={
                    'seen': {'status': self.status(self.K), 'assignees': [DANA]}}))
                [event] = [e for e in self.record()['history'] if e['event'] == 'keep']
                self.assertEqual([event[k] for k in ('task', 'field', 'value', 'word')],
                                 [self.K, 'assignees', [DANA], 'the user in chat'])
                self.assertIn('SYNCED', self.st('sync'))
                self.assertTrue(self.next().startswith(f'WAIT_HUMAN {self.K}'))
                # What was handed out comes back: a verdict is recorded, and nothing goes on.
                if stage:
                    self.assertIn(f'REVIEW {self.K} {stage}=PASS', self.verdict(stage, 'PASS'))
                for step in (['filter'], ['fixing'], ['done'], ['review', '--base', sha(1), '--head', sha(3)]):
                    self.assertIn('hand nothing of it on',
                                  self.st('task', '--task', self.K, '--status', *step, code=1))
                self.assertEqual((self.written(), self.item(self.K)), ([], board))
                # Given back, it has the fix rounds that it had.
                self.give(self.K, DEVELOPER)
                self.assertIn(f'CHANGED {self.K} owner=ai', self.st('sync'))
                [task] = self.record()['tasks']
                self.assertEqual((task['rounds'], 'taken' in task['board']), (before['rounds'], False))

    def test_a_subtask_that_a_sync_found_taken(self):
        self.started()
        self.to_review()
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which way')
        self.give(self.K, DANA)                                                    # the answer: I do it
        self.st('resume', '--note', 'n')
        self.written()
        self.assertIn(f'OWNER_CHANGED {self.K}', self.st('sync', code=10))
        self.assertIn('is not blocked', self.keep(self.K, code=1))
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'is it yours', '--ask', DANA, code=0)
        word = self.comment(DANA)
        self.assertIn(f'word=comment {word} of Name ({DANA})', self.keep(self.K, word))
        self.assertIn('SYNCED', self.st('sync'))
        self.assertTrue(self.next().startswith(f'WAIT_HUMAN {self.K}'))
        self.assertEqual([write for write in self.written() if write[0] == self.K], [])
        self.move(self.K, 'Done')
        self.st('sync')
        self.give(self.K, DEVELOPER)                                               # the other way round: no
        self.assertIn(f'OWNER_CHANGED {self.K} is already done as human', self.st('sync', code=10))
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'whose is it')
        self.assertIn(f'is not stopped over a change of {self.K}', self.keep(self.K, code=1))

    def test_what_was_seen_first_stays_until_the_stop_ends(self):
        for again in (lambda: self.st('sync', code=10), lambda: self.to_review(code=11)):
            for change in (lambda: self.move(self.K, 'Review'), lambda: self.give(self.K, LEE)):
                self.setUp()
                self.server.lists['/members'].append(member(LEE, 'human', 'lee', 'Lee'))
                self.started()
                self.give(self.K, DANA)
                self.st('sync', code=10)
                self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'is it yours', '--ask', DANA)
                word = self.comment(DANA)
                change()                                                           # after their word
                again()
                self.assertIn(f'NOT_KEPT {self.K}', self.keep(self.K, word, code=11))
                self.assertEqual(self.record()['tasks'][0]['owner'], 'ai')
                self.assertIn(f'KEPT {self.K} owner=human', self.keep(self.K))     # a new word, for what is there now

    def test_a_hand_off_that_comes_back_while_the_question_waits(self):
        self.started()
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which way', '--ask', DANA)
        self.give(self.K, DANA)
        word = self.comment(DANA)
        self.to_review(code=11)
        self.st('sync', code=11)
        self.assertIn(f'KEPT {self.K} owner=human', self.keep(self.K, word))

    def test_a_subtask_that_is_given_back_has_the_round_limit_it_had(self):
        step = 'task', '--task', self.K, '--status'
        for last in ('the limit', 'a new commit'):
            with self.subTest(last):
                self.setUp()
                self.started()
                for code in (0, 0, 0, 4) if last == 'the limit' else (0, 0, 0):
                    self.to_review()
                    self.verdict('review', 'FAIL')
                    self.st(*step, 'fixing', code=code)
                if last == 'a new commit':                                         # and no verdict on it yet
                    self.st(*step, 'review', '--head', sha(3))
                    self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n')
                self.give(self.K, DANA)
                self.st('sync', code=10)
                self.keep(self.K)
                self.give(self.K, DEVELOPER)
                self.st('sync')
                self.written()
                self.assertTrue(self.next().startswith(f'NEXT {self.K} status=todo rounds=3'))
                self.assertIn(f'BLOCKED {S} reason=RETRY_LIMIT', self.st(*step, 'implementing', code=4))
                self.assertEqual((self.record()['tasks'][0]['status'], self.written()), ('todo', []))
                self.st('resume', '--note', 'one more', '--more-rounds', '1')
                self.assertIn('status=implementing rounds=4', self.st(*step, 'implementing'))

    def test_a_fail_that_comes_while_a_person_has_the_subtask_counts_when_they_give_it_back(self):
        for taken_at, late, rounds in (('filter', ['filter FAIL'], 1), ('filter', ['filter PASS'], 0),
                                       ('filter', [], 0), ('review', ['review FAIL'], 1),
                                       ('review', ['review FAIL', 'filter PASS'], 0)):
            with self.subTest(taken_at, late=late):
                self.setUp()
                self.taken_at(taken_at)
                self.keep(self.K)
                for verdict in late:
                    self.verdict(*verdict.split())
                self.give(self.K, DEVELOPER)
                self.st('sync')
                self.assertIn(f'status=implementing rounds={rounds}',
                              self.st('task', '--task', self.K, '--status', 'implementing'))

    def test_only_the_person_that_the_stop_found_takes_it(self):
        self.server.lists['/members'].append(member(LEE, 'human', 'lee', 'Lee'))
        self.taken_at('review')
        self.give(self.K, LEE)
        out = self.keep(self.K, code=11)
        self.assertIn(f'NOT_KEPT {self.K} was changed again', out)
        self.assertIn(f'assigned to Lee ({LEE})', self.record()['blocked']['note'])
        self.give(self.K, DEVELOPER)                                               # given back, and moved
        self.move(self.K, 'Todo')
        self.assertIn('NOT_KEPT', self.keep(self.K, code=11))
        [task] = self.record()['tasks']
        self.assertEqual((task['owner'], task['status'], self.written()), ('ai', 'review', []))
        self.assertNotIn('kept', task['board'])
        self.give(self.K, LEE)
        self.st('resume', '--note', 'n', code=11)                                  # nothing is taken without a word
        self.assertEqual(self.record()['tasks'][0]['owner'], 'ai')

    def test_with_the_board_off_nothing_is_kept(self):
        self.changed()
        self.cfg['paca']['enabled'] = False
        self.assertIn('--keep needs the board', self.keep(self.K, code=1))


if __name__ == '__main__':
    unittest.main()
