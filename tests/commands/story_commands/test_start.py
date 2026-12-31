"""How a Story starts: the command open of devloop story."""
import json
import os
import subprocess
import threading
import unittest
from pathlib import Path
from unittest import mock

from commands.story_commands.settings_at_open import read_kit_commit
from shared.clock import time_text_with_milliseconds, utcnow
from shared.connections import KIT_COMMIT_TIMEOUT_SECONDS
from shared.paca.api import Paca, PacaError
from shared.story.claims import Claims
from shared.story.records import record_path
from shared.story.timing import NotMeasured, StoryPart, measure_story
from shared.team.clear_sessions import use_up_skip_mark
from shared.team.clearing_state import change_clearing_file, read_clearing_file
from shared.team.roles import ROLE_ORDER
from tests.helpers.conversations import write_claude_code_file, write_codex_file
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



class RecordAtOpenTest(StoryCase):
    """What `open` writes into the record because nothing can tell it later."""

    def setUp(self):
        super().setUp()
        self.kit = Path(self.tmp.name, 'outer', 'kit')
        self.kit.mkdir(parents=True)
        os.makedirs(self.cfg['state_dir'])
        patch = mock.patch('commands.story_commands.settings_at_open.KIT_FOLDER', self.kit)
        patch.start()
        self.addCleanup(patch.stop)

    def commit_in(self, folder):
        def git(*args):
            return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args], cwd=folder,
                                  check=True, capture_output=True, text=True).stdout.strip()
        git('init', '-q')
        git('commit', '-q', '--allow-empty', '-m', folder.name)
        return git('rev-parse', 'HEAD')

    def write_team(self, roles):
        Path(self.cfg['state_dir'], 'team.json').write_text(json.dumps({'session': 'the-session', 'roles': roles}))

    def settings(self):
        self.open()
        return self.record()['settings']

    def test_the_commit_is_that_of_the_kit_whatever_the_variables_of_git_say(self):
        outer, kit = self.commit_in(self.kit.parent), self.commit_in(self.kit)
        self.assertNotEqual(outer, kit)
        with mock.patch.dict(os.environ, {'GIT_DIR': str(self.kit.parent / '.git'), 'GIT_CONFIG_COUNT': 'x'}):
            self.assertEqual(self.settings()['kit_commit'], kit)

    def test_of_each_role_only_the_model_and_the_effort_are_recorded(self):
        agents = {role: {'id': f'id-{n}', 'profile': 'the-profile', 'provider': 'codex', 'model': f'model-{n}',
                         'label': 'the-label', 'effort': f'effort-{n}'} for n, role in enumerate(ROLE_ORDER)}
        agents[ROLE_ORDER[1]]['effort'] = ''
        del agents[ROLE_ORDER[2]], agents[ROLE_ORDER[3]]['model']
        self.write_team(agents)
        expected = {role: {'model': f'model-{n}', 'effort': f'effort-{n}'} for n, role in enumerate(ROLE_ORDER)}
        expected[ROLE_ORDER[1]]['effort'] = 'model default'
        expected[ROLE_ORDER[2]] = {'not_recorded': 'the record of the team does not have this role'}
        expected[ROLE_ORDER[3]] = {'not_recorded': 'the record of the team does not have its model and effort'}
        self.assertEqual(self.settings()['team'], expected)

    def test_an_agent_tool_counts_only_while_all_of_them_are_enabled_too(self):
        for all_tools, enabled in ((True, ['semble', 'agentsview']), (False, [])):
            with self.subTest(all_tools):
                self.setUp()
                self.cfg['agent_tools']['enabled'] = all_tools
                for tool, on in (('semble', True), ('chunkhound', False), ('agentsview', True)):
                    self.cfg['agent_tools'][tool]['enabled'] = on
                self.assertEqual(self.settings()['agent_tools'], enabled)

    def test_what_cannot_be_read_is_recorded_with_its_reason_and_without_a_path(self):
        self.commit_in(self.kit.parent)         # a repository above the kit is not the kit's
        settings = self.settings()
        self.assertEqual(settings['kit_commit'],
                         {'not_recorded': "git found no commit in the kit's folder: exit status 128"})
        self.assertEqual(settings['team'], {'not_recorded': 'there is no readable record of the team'})
        self.assertNotIn(self.tmp.name, json.dumps(self.record()))

    def test_a_git_that_does_not_start_or_does_not_end_is_a_reason_too(self):
        for error, why in ((FileNotFoundError(2, 'x', '/a/path'), 'git could not be started'),
                           (subprocess.TimeoutExpired('git', KIT_COMMIT_TIMEOUT_SECONDS), 'git took too long')):
            with mock.patch.object(subprocess, 'run', side_effect=error):
                self.assertEqual(read_kit_commit(), {'not_recorded': why})

    def test_the_clearing_is_recorded_before_it_is_forgotten(self):
        asked_at = '2026-01-02T03:04:05Z'
        with change_clearing_file(self.cfg) as clearing_file:
            clearing_file['clearing'] = {'id': 'a1', 'story': S, 'state': 'cleared', 'asked_at': asked_at,
                                         'sessions': {'devloop-conductor': 'x'}, 'cleared': '7/7'}
        self.open()
        self.assertEqual(self.record()['clearing'], {'state': 'cleared', 'asked_at': asked_at})
        self.assertNotIn('clearing', read_clearing_file(self.cfg))
        self.assertGreater(measure_story(self.record())['part_seconds'][StoryPart.TEAM_PREPARATION], 0)

    def write_clearing(self, **changes):
        """A finished clearing for this Story, with a time of its own for each role."""
        steps = {role: {'step': 'cleared', 'at': f'2026-01-02T03:04:1{n}Z'} for n, role in enumerate(ROLE_ORDER)}
        with change_clearing_file(self.cfg) as clearing_file:
            clearing_file['clearing'] = {'id': 'a1', 'story': S, 'state': 'cleared', 'asked_at': '2026-01-02T03:04:05Z',
                                         'sessions': steps, 'cleared': '7/7', **changes}
        return [step['at'] for step in steps.values()]

    def starts(self):
        """The start of each role's entry, in the order of the roles, with `opening` for the moment of the opening."""
        before = time_text_with_milliseconds(utcnow())
        self.open()
        after, sessions = time_text_with_milliseconds(utcnow()), self.record()['sessions']
        self.assertEqual([(entry['role'], entry['end']) for entry in sessions], [(role, None) for role in ROLE_ORDER])
        return ['opening' if before <= entry['start'] <= after else entry['start'] for entry in sessions]

    def test_each_role_has_an_entry_that_starts_when_the_clearing_for_this_story_cleared_its_session(self):
        cleared_at = self.write_clearing()
        self.assertEqual(self.starts(), cleared_at)

    def test_without_the_time_of_a_finished_clearing_for_this_story_an_entry_starts_at_the_opening(self):
        for name, changes in (('none', None), ('of another Story', {'story': 'APPAI-1'}),
                              ('half-way', {'state': 'clearing'}), ('skipped', {'state': 'skipped'}),
                              ('no times', {'sessions': {ROLE_ORDER[0]: 'x', ROLE_ORDER[1]: {'step': 'cleared'}}})):
            with self.subTest(name):
                self.setUp()
                if changes:
                    self.write_clearing(**changes)
                self.assertEqual(self.starts(), ['opening'] * 7)

    def test_an_entry_has_the_provider_of_the_running_agent_and_the_session_that_was_written_to_last(self):
        developer, hard, reviewer, reviewer_hard = ROLE_ORDER[1:5]
        folder = Path(self.tmp.name).resolve()
        for role in ROLE_ORDER:
            self.cfg['team'][role]['workdir'] = str(folder / role)
        self.write_team({developer: {'provider': 'codex'}, hard: {'provider': 'claude_code'}})
        write_claude_code_file(self.cfg, 'not-its-provider', folder / developer, '2026-01-02T03:04:09.000Z')
        write_codex_file(self.cfg, 'c1', folder / developer, '2026-01-02T03:04:01.000Z', '2026-01-02T03:04:07.501Z')
        write_codex_file(self.cfg, 'c2', folder / developer, '2026-01-02T03:04:02.000Z', '2026-01-02T03:04:07.500Z')
        for name in ('s1', 's2'):
            write_claude_code_file(self.cfg, name, folder / hard, '2026-01-02T03:04:07.500Z')
        write_codex_file(self.cfg, 'c3', folder / reviewer, '2026-01-02T03:04:01.000Z', '2026-01-02T03:04:02.000Z')
        self.open()
        entries = {entry['role']: (entry['provider'], entry['session_id']) for entry in self.record()['sessions']}
        self.assertEqual([entries[role] for role in (developer, hard, reviewer, reviewer_hard)], [
            ('codex', 'c1'), ('claude_code', {'not_recorded': 'more than one conversation file fits'}),
            ('codex', 'c3'), ('codex', {'not_recorded': 'no conversation file fits'})])
        self.assertEqual(json.loads(self.st('show'))['sessions'], self.record()['sessions'])

    def test_a_session_id_of_codex_that_is_no_text_is_a_reason(self):
        self.write_team({role: {'provider': 'codex'} for role in ROLE_ORDER[:3]})
        for role, session_id in zip(ROLE_ORDER, ([], None, '')):
            folder = Path(self.tmp.name).resolve() / role
            self.cfg['team'][role]['workdir'] = str(folder)
            write_codex_file(self.cfg, session_id, folder, '2026-01-02T03:04:01.000Z', '2026-01-02T03:04:02.000Z')
        self.open()
        self.assertEqual([entry['session_id'] for entry in self.record()['sessions'][:3]],
                         [{'not_recorded': 'the conversation files could not be read: ValueError'}] * 3)

    def test_a_skipped_clearing_has_only_its_state(self):
        with change_clearing_file(self.cfg) as clearing_file:
            clearing_file['skip'] = {'by': 'Dana'}
        use_up_skip_mark(self.cfg, S)
        self.open()
        self.assertEqual(self.record()['clearing'], {'state': 'skipped'})

    def test_without_a_clearing_the_record_says_that_there_was_none(self):
        self.open()
        self.assertIsNone(self.record()['clearing'])
        self.assertEqual(measure_story(self.record())['part_seconds'][StoryPart.TEAM_PREPARATION],
                         NotMeasured.NO_CLEARING)


if __name__ == '__main__':
    unittest.main()
