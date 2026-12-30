"""The tasks of a Story against the subtasks on the board: add-task, sync, planned and drop-task of devloop story."""
import unittest
from unittest import mock

from shared.paca.api import Paca, PacaError
from tests.helpers.paca import CONDUCTOR, DANA, DEVELOPER, HELPER, uid
from tests.helpers.story import S, StoryCase, sha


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
        self.assertIn('REFUSED run devloop story sync', self.st('planned', code=1))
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
        self.cfg['paca']['members']['devloop-filter-hard'] = uid(78)       # a role that left: a person, by the rule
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

    def test_only_a_done_task_of_the_team_comes_with_the_address_of_its_reviewed_commit(self):
        self.open()
        self.add('APPAI-457')
        self.st('sync')
        self.st('planned')
        self.st('task', '--task', 'APPAI-457', '--status', 'implementing', '--lane', 'normal')
        self.st('task', '--task', 'APPAI-457', '--status', 'review', '--base', sha(9), '--head', sha(10))
        for stage in ('review', 'filter'):
            self.st('review', '--task', 'APPAI-457', '--stage', stage, '--verdict', 'PASS', '--head', sha(10),
                    '--report', 'r')
        self.assertEqual(self.st('task', '--task', 'APPAI-457', '--status', 'done'),
                         'TASK APPAI-457 status=done rounds=0\n'
                         f'COMMIT https://github.com/owner/repo/commit/{sha(10)}\n')
        self.assertNotIn('COMMIT', self.st('task', '--task', 'APPAI-457', '--status', 'review', '--head', sha(11)))
        self.cfg['paca']['enabled'] = False                 # only then is a person's task set to done by a command
        self.st('add-task', '--task', 'APPAI-458', '--summary', 'b', '--owner', 'human')
        self.assertEqual(self.st('task', '--task', 'APPAI-458', '--status', 'done'),
                         'TASK APPAI-458 status=done rounds=0\n')

    def test_a_board_that_cannot_be_read_changes_nothing(self):
        self.open()
        self.add('APPAI-457')
        before = self.record()
        for read in ('task', 'members', 'subtasks'):
            with mock.patch.object(Paca, read, side_effect=PacaError(503, 'down')):
                self.assertIn(f'PACA_UNREADABLE {S}: paca 503: down', self.st('sync', code=1))
            self.assertEqual(self.record(), before)


if __name__ == '__main__':
    unittest.main()
