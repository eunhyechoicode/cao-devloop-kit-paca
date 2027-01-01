"""Which session each entry in the record of a Story gets when the Story is closed, and when one without a session used
nothing."""
import json
import tempfile
import unittest
from pathlib import Path

from shared.team.roles import ROLE_ORDER
from shared.team.story_sessions import end_sessions, used_nothing
from tests.helpers.conversations import write_claude_code_file, write_codex_file

CONDUCTOR, DEVELOPER, HARD, REVIEWER = ROLE_ORDER[:4]
NONE_FITS = {'not_recorded': 'no conversation file fits'}
UNREADABLE = {'not_recorded': 'the conversation files could not be read: ValueError'}


def at(second):
    return f'2026-01-02T03:04:{second:06.3f}Z'


class EndSessionsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.cfg = {'conversation_folders': {name: str(self.folder / name) for name in ('claude_code', 'codex')},
                    'team': {role: {'workdir': str(self.folder / role)} for role in (DEVELOPER, HARD, REVIEWER)}}

    def write(self, session_id, *seconds, role=DEVELOPER):
        write_claude_code_file(self.cfg, session_id, self.folder / role, *map(at, seconds))

    def ids(self, *entries):
        """The session id of each entry after the closing. An entry: its start, its end and what it has already."""
        sessions = [{'role': DEVELOPER, 'provider': 'claude_code', 'session_id': {'not_recorded': 'why'},
                     'start': at(start), 'end': end and at(end), **more} for start, end, more in entries]
        end_sessions(self.cfg, {'sessions': sessions})
        self.assertTrue(all(session['end'] for session in sessions))
        return [session['session_id'] for session in sessions]

    def test_the_entry_of_the_opening_gets_what_was_written_to_from_its_start_on_and_began_before_its_end(self):
        self.write('ended-before', 1, 10.499)
        self.write('began-at-the-end', 20.25, 30)
        self.assertEqual(self.ids((10.5, 20.25, {})), [NONE_FITS])
        for name, *seconds in (('in-use', 10.499, 10.5), ('began-after', 20.249, 30)):
            self.write(name, *seconds, role=HARD)
            self.assertEqual(self.ids((10.5, 20.25, {'role': HARD})), [name])
            [file] = self.folder.glob(f'claude_code/*/{name}.jsonl')
            file.unlink()

    def test_a_session_id_of_codex_that_is_no_text_is_a_reason(self):
        for session_id in ([], None, ''):
            write_codex_file(self.cfg, session_id, self.folder / REVIEWER, at(5), at(20))
            self.assertEqual(self.ids((10, None, {'role': REVIEWER, 'provider': 'codex'})), [UNREADABLE])
            [file] = self.folder.glob('codex/*/*/*/*')
            file.unlink()

    def test_a_later_entry_gets_only_what_began_from_its_start_until_its_end(self):
        self.write('first', 1, 59)
        self.write('before', 20.249, 59)
        self.write('after', 30.25, 59)
        entries = (10, 20.25, {'session_id': 'first'}), (20.25, 30.25, {}), (30.25, None, {})
        self.assertEqual(self.ids(*entries), ['first', NONE_FITS, 'after'])
        self.write('from-its-start', 20.25, 21)
        self.assertEqual(self.ids(*entries), ['first', 'from-its-start', 'after'])

    def test_two_files_that_fit_alike_are_a_reason(self):
        self.write('s1', 1, 59)
        self.write('s2', 2, 50)
        self.assertEqual(self.ids((10, None, {})), [{'not_recorded': 'more than one conversation file fits'}])

    def test_two_roles_in_one_folder_never_get_the_same_session(self):
        self.cfg['team'][HARD] = self.cfg['team'][DEVELOPER]
        self.write('s1', 1, 59)
        self.assertEqual(self.ids((10, None, {}), (10, None, {'role': HARD})),
                         [{'not_recorded': 'its conversation file fits another role too'}] * 2)
        self.assertEqual(self.ids((10, None, {'session_id': 's1'}), (10, None, {'role': HARD})), ['s1', NONE_FITS])

    def test_an_entry_that_has_its_session_and_its_end_keeps_both(self):
        self.write('s1', 1, 59)
        data = {'sessions': [{'role': DEVELOPER, 'provider': 'claude_code', 'session_id': 's0', 'start': at(10),
                              'end': at(20)}]}
        before = json.dumps(data)
        end_sessions(self.cfg, data)
        self.assertEqual(json.dumps(data), before)

    def test_what_cannot_be_read_is_a_reason_without_a_path(self):
        self.write('s1', 1, 59)
        [file] = self.folder.glob('claude_code/*/s1.jsonl')
        file.write_text(file.read_text().replace(at(59), 'soon'))
        self.write('s2', 1, 59, role=HARD)
        self.cfg['team'][REVIEWER]['workdir'] = ''
        self.assertEqual(self.ids((10, None, {}), (10, None, {'role': HARD}), (10, None, {'role': REVIEWER})), [
            UNREADABLE, 's2', {'not_recorded': 'the settings name no working folder for this role'}])

    def test_a_record_without_entries_stays_as_it_is(self):
        data = {'story': 'K-1'}
        end_sessions(self.cfg, data)
        self.assertEqual(data, {'story': 'K-1'})


class UsedNothingTest(unittest.TestCase):
    """A closed Story in which the developer wrote the code, and the hard lane's developer has no conversation."""
    def setUp(self):
        self.cfg = {'team': {DEVELOPER: {'workdir': '/clones/a'}, HARD: {'workdir': '/clones/b'},
                             CONDUCTOR: {'workdir': '/kit'}}}
        self.hard = {'role': HARD, 'provider': 'claude_code', 'session_id': NONE_FITS, 'start': at(10), 'end': at(20)}
        self.developer = {**self.hard, 'role': DEVELOPER, 'session_id': 's1', 'end': at(50)}
        self.step = {'at': '2026-01-02T03:04:12Z', 'event': 'task', 'task': 'K-2', 'status': 'implementing',
                     'role': DEVELOPER}

    def used_nothing(self):
        return used_nothing(self.cfg, {'sessions': [self.developer, self.hard], 'history': [
            self.step, {'at': '2026-01-02T03:04:40Z', 'event': 'close'}]}, self.hard)

    def test_a_role_without_a_conversation_and_without_work_used_nothing(self):
        self.assertTrue(self.used_nothing())

    def test_what_is_not_known_is_never_nothing(self):
        for name, changed, changes in (
                ('it had work', 'step', {'role': HARD}), ('a step names no role', 'step', {'role': None}),
                ('the conductor always has work', 'hard', {'role': CONDUCTOR}),
                ('more than one file fits', 'hard',
                 {'session_id': {'not_recorded': 'more than one conversation file fits'}}),
                ('the files could not be read', 'hard', {'session_id': UNREADABLE}),
                ('the Story is open', 'developer', {'end': None})):
            with self.subTest(name):
                self.setUp()
                getattr(self, changed).update(changes)
                self.assertFalse(self.used_nothing())

    def test_a_record_of_an_older_kit_has_the_old_names(self):
        self.developer['role'] = self.step['role'] = 'developer'
        self.hard['role'] = 'developer_hard'
        self.assertTrue(self.used_nothing())
        self.step['role'] = 'developer_hard'
        self.assertFalse(self.used_nothing())
        self.step['role'], self.hard['role'] = 'developer', 'conductor'
        self.assertFalse(self.used_nothing())

    def test_two_roles_with_one_provider_in_one_folder_cannot_be_told_apart(self):
        self.cfg['team'][HARD]['workdir'] = '/clones/b/../a'
        for session_id in ('s1', NONE_FITS):        # one of them got the only conversation, or none did
            self.developer['session_id'] = session_id
            self.assertFalse(self.used_nothing())
        self.developer['provider'] = 'codex'
        self.assertTrue(self.used_nothing())


if __name__ == '__main__':
    unittest.main()
