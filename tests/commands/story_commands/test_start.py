"""How a Story starts: the command open of devloop story."""
import json
import os
import threading
import unittest
from unittest import mock

from shared.paca.api import Paca, PacaError
from shared.story.claims import Claims
from shared.story.records import record_path
from tests.helpers.paca import CONDUCTOR, DANA, DEVELOPER, HELPER, task, uid
from tests.helpers.receiver import settings
from tests.helpers.story import S, StoryCase, sha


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
        for role, wrong, words in (('devloop-conductor', DANA, 'of the kind human'),
                                   ('devloop-filter-hard', HELPER, 'of the kind agent'),
                                   ('devloop-reviewer', uid(99), 'no member of it')):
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
        self.assertEqual((os.path.exists(record_path(self.cfg, S)), claims.all()), (False, before))
        claims.put(S, uid(556), 'sending')                        # it can be there before CAO's answer is
        self.open()
        self.assertEqual([claim['state'] for claim in claims.all()], ['delivered', 'accepted'])

    def test_without_a_receiver_or_without_the_board_a_story_is_opened_at_once(self):
        for board, empty in ((True, {'cert_file': ''}), (False, {})):
            self.cfg['paca']['enabled'] = board
            self.cfg['paca_receiver'] = dict(settings(self.dir, port=9890)['paca_receiver'], **empty)
            self.open()
            os.remove(record_path(self.cfg, S))
            os.remove(Claims(self.cfg).path)

    def test_a_key_that_was_taken_with_another_board_id_is_refused(self):
        Claims(self.cfg).put(S, uid(77), 'delivered')
        self.assertIn(f'REFUSED MISMATCH {S} was taken with the board id {uid(77)}, not {uid(556)}', self.open(code=1))

    def test_a_story_that_ran_under_another_key_is_not_opened_again(self):
        path = record_path(self.cfg, 'OLD-456')
        with open(path, 'w') as fh:
            json.dump({'story': 'OLD-456', 'state': 'abandoned', 'story_id': uid(556)}, fh)
        self.assertIn('REFUSED EXISTS OLD-456', self.open(code=1))
        self.assertEqual((os.path.exists(record_path(self.cfg, S)), Claims(self.cfg).all()), (False, []))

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
        with open(record_path(self.cfg, 'APPAI-1'), 'w') as fh:
            fh.write('{')
        self.assertIn('REFUSED ACTIVE APPAI-1', self.open(code=1))

    def test_open_waits_for_the_list(self):
        with Claims(self.cfg).locked():
            other = threading.Thread(target=self.open)
            other.start()
            other.join(0.5)
            self.assertTrue(other.is_alive())
            self.assertFalse(os.path.exists(record_path(self.cfg, S)))
        other.join()
        self.assertEqual(self.record()['state'], 'tasks')

    def test_wrong_settings_stop_the_start(self):
        self.cfg['clones']['task_reviewer'] = '/srv/reviewer'
        self.assertIn('clones.task_reviewer is from an older kit', self.open(code=1))


if __name__ == '__main__':
    unittest.main()
