"""What the commands of devloop story write to the board, and what becomes of a write that fails."""
import unittest
from unittest import mock

from shared.paca.api import Paca, PacaError
from tests.helpers.paca import CONDUCTOR, DANA, DEVELOPER, HELPER, STATUS, TYPE, uid
from tests.helpers.story import S, TaskUnderWayCase, sha


class WriteTest(TaskUnderWayCase):
    """What commands/story.py writes to the board, and what becomes of a write that fails."""

    def test_every_step_shows_with_the_role_that_has_it(self):
        self.open()
        self.assertEqual(self.written(), [(S, 'In Progress')])
        self.add('APPAI-457', who=[HELPER], status='Backlog')
        self.add('APPAI-458')
        self.st('sync')
        self.st('planned')
        self.assertEqual(self.written(), [])                                # nothing has started
        for key, lane, hard in (('APPAI-457', 'normal', ''), ('APPAI-458', 'hard', '-hard')):
            step = lambda status, *args: self.st('task', '--task', key, '--status', status, *args)
            review = lambda stage, verdict: self.st('review', '--task', key, '--stage', stage, '--verdict', verdict,
                                                    '--head', sha(2), '--report', 'r')
            self.assertEqual(step('implementing', '--lane', lane),
                             f'TASK {key} status=implementing rounds=0 to=devloop-developer{hard}\n')
            self.assertEqual(self.written(), [(key, 'In Progress'), (key, 'devloop-developer' + hard)])
            for rounds in range(3):
                step('review', '--base', sha(1), '--head', sha(2))
                lane = '-hard' if rounds == 2 else hard                     # after two fixes the hard lane looks
                self.assertEqual(self.written(), [(key, 'Review'), (key, 'devloop-reviewer' + lane)])
                review('review', 'PASS')
                step('filter')
                self.assertEqual(self.written(), [(key, 'devloop-filter' + lane)])
                review('filter', 'PASS' if rounds == 2 else 'FAIL')
                if rounds < 2:
                    step('fixing')
                    self.assertEqual(self.written(), [(key, 'In Progress'), (key, 'devloop-developer' + hard)])
            self.assertEqual(step('done').splitlines()[0], f'TASK {key} status=done rounds=2')
            self.assertEqual(self.written(), [(key, 'Done')])               # it keeps the assignee it has
            self.st('sync')
        self.st('pr', '--number', '7', '--head', sha(20))
        self.assertEqual(self.written(), [(S, 'Pull request: https://github.com/owner/repo/pull/7')])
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
        self.shows('In Progress', 'devloop-developer-hard')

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
        self.assertEqual(self.written(), [(S, 'Pull request: https://github.com/owner/repo/pull/7')])

    def test_a_write_that_did_not_reach_paca_is_made_by_the_next_command(self):
        self.started()
        self.server.instead = (503, b'down')
        out = self.to_review()
        self.assertIn("BOARD_BEHIND APPAI-457 was to have the status 'Review': paca 503: down", out)
        self.assertIn('TASK APPAI-457 status=review', out)                  # the record has it, and the work goes on
        self.assertTrue(self.next().startswith('NEXT APPAI-457 status=review'))
        self.assertIn('BOARD_BEHIND', self.st('ack', '--note', 'n'))
        self.server.instead = None
        self.shows('In Progress', 'devloop-developer')
        self.assertNotIn('BOARD', self.st('ack', '--note', 'n'))
        self.shows('Review', 'devloop-reviewer')
        self.assertEqual(self.written(), [('APPAI-457', 'Review'), ('APPAI-457', 'devloop-reviewer')])
        self.st('ack', '--note', 'n')
        self.assertEqual(self.written(), [])

    def test_a_write_whose_answer_was_lost_is_not_made_twice(self):
        for role in ('devloop-reviewer', 'devloop-filter'):
            with self.subTest(role):
                self.setUp()
                self.started()
                self.server.lose = lambda paca: None
                self.assertIn('the outcome of this write is unknown', self.to_review())
                self.assertEqual(self.written(), [('APPAI-457', 'Review')])
                self.assertIn('was to have the assignee devloop-reviewer', self.st('ack', '--note', 'n'))
                self.assertEqual(self.written(), [('APPAI-457', 'devloop-reviewer')])
                if role == 'devloop-filter':                                # the work goes on while Paca is away
                    self.server.instead = (503, b'down')
                    self.st('review', '--task', 'APPAI-457', '--stage', 'review', '--verdict', 'PASS',
                            '--head', sha(2), '--report', 'r')
                    self.st('task', '--task', 'APPAI-457', '--status', 'filter')
                self.server.lose = self.server.instead = None
                self.st('sync')
                self.assertEqual(self.written(),
                                 [] if role == 'devloop-reviewer' else [('APPAI-457', 'devloop-filter')])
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
                    self.assertIn('BOARD_BEHIND APPAI-457 was to have the assignee devloop-reviewer', self.to_review())
                self.assertEqual(self.written(), [('APPAI-457', 'Review')])
                self.shows('Review', 'devloop-developer')
                self.st('ack', '--note', 'n')
                self.assertEqual(self.written(), [('APPAI-457', 'devloop-reviewer')])

    def test_a_command_that_ends_in_the_middle_of_a_write_leaves_it_to_the_next(self):
        real = Paca.set_status

        def cut_off(*args):
            real(*args)
            raise KeyboardInterrupt
        for then, left in ((('ack', '--note', 'n'), ('APPAI-457', 'devloop-reviewer')),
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
        reviewer = self.cfg['paca']['members']['devloop-reviewer']
        theirs = ((lambda: self.move('APPAI-457', 'Todo'), "has status 'Todo', assigned to Developer"),
                  (lambda: self.move('APPAI-457', 'Review'), "has status 'Review', assigned to Developer"),   # not our Review
                  (lambda: self.give('APPAI-457', DANA), "has status 'In Progress', assigned to Dana Kim"),
                  # Not the first half of ours: the status goes first.
                  (lambda: self.give('APPAI-457', reviewer), "has status 'In Progress', assigned to devloop-reviewer"))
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
                    self.shows('Review', 'devloop-reviewer')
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
        self.assertEqual(self.written(), [('APPAI-457', 'devloop-reviewer')])
        self.give('APPAI-457', DEVELOPER)
        reviewer = self.cfg['paca']['members']['devloop-reviewer']
        self.assertIn(f'set its assignee to devloop-reviewer ({reviewer}) alone to go on',
                      self.st('ack', '--note', 'n', code=11))
        self.give('APPAI-457', reviewer)
        self.st('resume', '--note', 'put right')
        self.assertEqual((self.written(), self.record()['blocked']), ([], None))

    def test_an_edit_does_not_hide_a_write_that_went_through(self):
        self.lost_review()
        self.change('APPAI-457', title='New')
        self.st('ack', '--note', 'n')
        self.assertEqual(self.written(), [('APPAI-457', 'devloop-reviewer')])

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
                self.assertEqual(self.written(), [('APPAI-457', 'devloop-reviewer')])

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
        self.shows('In Progress', 'devloop-developer')

    def test_the_stop_names_the_field_that_is_written(self):
        self.started()
        self.to_review()
        self.st('review', '--task', 'APPAI-457', '--stage', 'review', '--verdict', 'PASS', '--head', sha(2), '--report', 'r')
        self.give('APPAI-457', DANA)
        self.assertIn('BOARD_REFUSED APPAI-457 was to have the assignee devloop-filter: ',
                      self.st('task', '--task', 'APPAI-457', '--status', 'filter', code=11))

    def test_a_refused_write_stops_the_story(self):
        for answer, reason, words in (((403, b'forbidden'), 'INFRASTRUCTURE', 'paca 403: forbidden'),
                                      ((412, b'{}'), 'HUMAN_DECISION', 'paca 412: nothing was changed'),
                                      ((409, b'a blocker is open'), 'INFRASTRUCTURE', 'paca 409: a blocker is open')):
            for write, what in (('set_status', "the status 'Review'"),
                                ('set_assignees', 'the assignee devloop-reviewer')):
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
                    self.shows('Review', 'devloop-reviewer')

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
                self.shows('In Progress', 'devloop-developer')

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
                    self.shows('In Progress', 'devloop-developer')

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


if __name__ == '__main__':
    unittest.main()
