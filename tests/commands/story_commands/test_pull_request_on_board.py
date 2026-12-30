"""The pull request of a Story on the board: its links to the Story and its subtasks, or a comment with its address."""
import unittest
from unittest import mock

from shared.paca.api import Paca
from shared.story.records import write_auto_merge
from tests.helpers.paca import CONDUCTOR, DANA, TYPE, StandIn, activity, uid
from tests.helpers.story import S, StoryCase, sha

REPOSITORY = {'id': uid(71), 'host': 'github.com', 'full_path': 'owner/repo'}
LINK, COMMENTS, REPOSITORIES = '/git/change-requests', '/activities', '/git/repositories'
ADDRESS = {'text': 'Pull request: https://github.com/owner/repo/pull/7'}


class Failing(StandIn):
    """Answers a request whose path has one of these ends with that status, and does nothing for it."""

    def status(self):
        return next((status for end, status in self.server.failing.items() if self.route()[0].endswith(end)), None)

    def do_GET(self):
        if not self.status():
            return super().do_GET()
        self.server.seen.append(self.route())
        self.answer(self.status(), {'success': False, 'error': 'failing'})

    def write(self, path, body):
        return (self.status(), 'FAILING') if self.status() else super().write(path, body)


class PullRequestOnBoardTest(StoryCase):
    def setUp(self):
        super().setUp()
        self.server.failing, self.server.RequestHandlerClass = {}, Failing
        self.server.lists[REPOSITORIES] = [REPOSITORY]

    def linked(self):
        """The tasks to which the pull request was to be linked since the last look, in the order of the requests."""
        keys = {f"/tasks/{t['id']}{LINK}": f"APPAI-{t['task_number']}" for t in self.server.tasks}
        found = [keys[path] for _, path, *_ in self.server.writes if path in keys]
        self.server.writes.clear()
        return found

    def addresses(self):
        return [c['id'] for c in self.server.activities.get(456, []) if c['content'] == ADDRESS]

    def later(self):
        return self.st('ack', '--note', 'n')

    def link_of(self, key):
        return self.item(key)['id'] + LINK

    def to_done(self):
        """From the open pull request to the Story that is Done on the board, all but the close."""
        self.to_gate()
        self.merged = True
        self.st('merged')
        self.st('result', '--tests', 'all pass')
        for step in ('field', 'comment'):
            self.st('reported', '--step', step)
        self.assertEqual(self.status(), 'Done')

    # The links ------------------------------------------------------------------------
    def test_each_task_is_linked_once_while_it_is_open_and_once_after_the_merge(self):
        self.to_pull_request()
        self.assertEqual(self.linked(), [S, 'APPAI-457'])
        self.assertEqual(self.server.linked_pull_requests,
                         {(self.item(key)['id'], uid(71), '7') for key in (S, 'APPAI-457')})
        self.add('APPAI-460', 'Bug')
        self.st('sync')
        self.assertEqual(self.linked(), ['APPAI-460'])
        self.st('sync')                         # it replaces the board entry of the Bug, which has not started
        self.later()
        self.assertEqual((self.linked(), self.addresses()), ([], []))
        self.do_task('APPAI-460', 30)
        self.st('sync')
        self.st('docs', '--head', sha(31))
        self.to_gate(31)
        self.merged = True
        self.assertEqual(self.linked(), [])
        self.st('merged')
        self.assertEqual(self.linked(), [S, 'APPAI-457', 'APPAI-460'])
        self.st('merged')
        self.assertEqual(self.linked(), [])

    def test_a_link_that_failed_is_tried_again_and_after_the_merge_only_once_for_both(self):
        self.open()
        self.server.failing = {LINK: 503}
        self.build()
        self.assertEqual(self.linked(), [S])    # no answer: the round ends there
        self.server.failing = {self.link_of(S): 422}
        self.assertIn(f'NOT_SHOWN pull request #7 on the board: no link to {S}: paca 422', self.later())
        self.assertEqual(self.linked(), [S, 'APPAI-457'])
        self.assertNotIn('APPAI-457', self.later())
        self.assertEqual(self.linked(), [S])
        self.to_gate()
        self.server.failing, self.merged = {}, True
        self.server.writes.clear()
        self.assertNotIn('NOT_SHOWN', self.st('merged'))
        self.assertEqual(self.linked(), [S, 'APPAI-457'])
        self.later()
        self.assertEqual(self.linked(), [])

    def test_only_the_story_and_the_teams_subtasks_that_are_there_now_get_a_call(self):
        self.server.failing = {LINK: 503}
        self.to_pull_request()
        for key, who in (('APPAI-461', []), ('APPAI-462', []), ('APPAI-463', []), ('APPAI-464', [DANA]),
                         ('APPAI-466', [])):
            self.add(key, who=who)
        self.st('sync')
        self.st('drop-task', '--task', 'APPAI-457', '--note', 'not wanted')     # done: it stays in the record
        self.take_out('APPAI-461')
        self.give('APPAI-462', DANA)
        self.give('APPAI-464')                  # Dana's in the record still
        self.add('APPAI-465')                   # not in the record yet
        self.change('APPAI-466', task_type_id=TYPE['Epic'])
        self.server.failing = {}
        self.linked()
        self.assertNotIn('NOT_SHOWN', self.later())
        self.assertEqual(self.linked(), [S, 'APPAI-463'])

    def test_the_board_is_read_again_before_each_link(self):
        changes = ((lambda: self.take_out('APPAI-457'), [S, 'APPAI-458'], None),
                   (lambda: self.give('APPAI-457', DANA), [S, 'APPAI-458'], None),
                   (lambda: self.move(S, 'Refinement'), [S], "a person set it to 'Refinement'"),
                   (lambda: self.give(S, DANA), [S], 'no longer to the conductor'),
                   (lambda: self.server.failing.update({'/tasks': 503}), [S], 'paca 503'))
        for number, (change, linked, why) in enumerate(changes):
            with self.subTest(number):
                self.setUp()
                self.server.failing = {LINK: 503}
                self.to_pull_request()
                self.add('APPAI-458')
                self.st('sync')
                self.linked()
                self.server.seen.clear()
                self.server.failing, self.server.meanwhile = {}, change     # during the link of the Story
                out = self.later()
                self.assertEqual(self.linked(), linked)
                self.assertEqual('no link to APPAI-457, APPAI-458: ' in out, bool(why))
                self.assertIn(why or '', out)
                self.assertLessEqual(len(self.asked('/tasks')), len(linked))    # none after one without an answer

    # The comment ----------------------------------------------------------------------
    def test_no_comment_on_a_story_that_is_stopped_while_its_comments_are_read(self):
        self.server.lists[REPOSITORIES] = []
        with mock.patch.object(Paca, 'comments', lambda *_: self.move(S, 'Refinement') or []):
            self.to_pull_request()
        self.assertEqual(self.addresses(), [])

    def test_one_comment_without_a_linked_repository_or_the_right_to_ask(self):
        for repositories, failing in (([], {}), ([REPOSITORY], {REPOSITORIES: 403})):
            with self.subTest(failing):
                self.setUp()
                self.server.lists[REPOSITORIES], self.server.failing = repositories, failing
                self.to_pull_request()
                comment, = self.addresses()
                self.assertNotIn('NOT_SHOWN', self.later())
                self.assertEqual((self.addresses(), self.linked()), ([comment], []))
                self.server.lists[REPOSITORIES], self.server.failing = [REPOSITORY], {}     # a person linked it since
                self.later()
                self.assertEqual((self.addresses(), self.linked()), ([comment], [S, 'APPAI-457']))

    def test_a_comment_whose_answer_was_lost_is_found_again(self):
        self.server.lists[REPOSITORIES] = []
        self.server.activities[456] = [
            activity(22, 'comment', CONDUCTOR, 'Conductor', {'text': f"{ADDRESS['text']}0"}),
            activity(21, 'comment', CONDUCTOR, 'Conductor', {'text': f"{ADDRESS['text']} is open."}),
            activity(20, 'comment', DANA, 'Dana', ADDRESS)]     # a person's is not the kit's
        lost = lambda paca: paca.answer(500, {'success': False})
        self.server.meanwhile = lambda: setattr(
            self.server, 'lose', lost if self.server.writes[-1][1].endswith('/comments') else None)
        self.to_pull_request()
        self.assertEqual(len(self.addresses()), 2)
        for number in (27, 28, 29):             # so that it is not on the first page
            self.server.activities[456].insert(0, activity(number, 'comment', DANA, 'Dana', {'text': 'Later.'}))
        self.server.failing = {COMMENTS: 503}
        self.assertIn(f'NOT_SHOWN pull request #7 on the board: no comment with its address on {S}: paca 503',
                      self.later())
        self.server.failing = {}
        self.assertNotIn('NOT_SHOWN', self.later())
        self.assertEqual(len(self.addresses()), 2)
        self.assertEqual(self.record()['pr_on_board']['comment'], self.addresses()[0])

    # What a failure changes -----------------------------------------------------------
    def test_a_story_is_closed_without_its_links_and_names_them_once(self):
        self.server.failing = {LINK: 422}
        self.to_pull_request()
        self.assertNotIn('NOT_SHOWN', self.st('close', '--result', 'merged', code=9))
        self.to_done()
        self.linked()
        self.server.failing = {self.link_of('APPAI-457'): 422}      # the last try makes the other one
        out = self.st('close', '--result', 'merged')
        self.assertEqual(self.linked(), [S, 'APPAI-457'])
        self.assertEqual((out.count('NOT_SHOWN'), f'CLOSED {S} merged' in out), (1, True))
        self.assertIn('no link to APPAI-457: paca 422', out)
        self.server.seen.clear()
        self.later()
        self.assertEqual((self.server.seen, self.linked()), ([], []))

    def test_a_comment_that_failed_is_not_made_after_the_merge_but_named(self):
        for arrived in (False, True):
            with self.subTest(arrived=arrived):
                self.setUp()
                self.server.lists[REPOSITORIES], self.server.failing = [], {COMMENTS: 503}
                self.to_pull_request()
                self.server.failing = {'/comments': 403}
                self.assertIn('NOT_SHOWN', self.later())
                self.to_done()
                self.server.failing = {}
                self.assertNotIn('NOT_SHOWN', self.later())
                if arrived:                     # the answer to the kit's try was lost
                    self.server.activities[456] = [activity(20, 'comment', CONDUCTOR, 'Conductor', ADDRESS)]
                out = self.st('close', '--result', 'merged')
                self.assertEqual(out.count('no comment with its address'), not arrived)
                self.assertEqual((len(self.addresses()), self.record()['state']), (arrived, 'merged'))

    def test_the_close_names_a_comment_that_was_due_also_when_the_repository_is_not_known(self):
        self.server.lists[REPOSITORIES], self.server.failing = [], {'/comments': 403}
        self.to_pull_request()
        self.to_done()
        self.server.failing = {REPOSITORIES: 503}
        self.assertNotIn('no comment', self.later())
        out = self.st('close', '--result', 'merged')
        self.assertIn(f'no comment with its address on {S}; no link to {S}, APPAI-457: paca 503', out)
        self.assertEqual((out.count('NOT_SHOWN'), self.server.seen[-1][0]), (1, REPOSITORIES))

    def test_the_close_names_a_comment_that_was_due_also_when_each_link_after_the_merge_is_made(self):
        self.server.lists[REPOSITORIES], self.server.failing = [], {'/comments': 403}
        self.to_pull_request()
        self.to_gate()
        self.server.lists[REPOSITORIES], self.merged = [REPOSITORY], True       # a person linked it after the merge
        self.st('merged')
        self.assertEqual(self.linked(), [S, 'APPAI-457'])
        self.to_done()
        self.assertIn(f'on the board: no comment with its address on {S} (the', self.st('close', '--result', 'merged'))

    def test_the_close_names_the_links_after_the_merge_and_no_comment_that_was_not_due(self):
        for repositories in ([REPOSITORY], []):
            with self.subTest(repositories):
                self.setUp()
                self.server.lists[REPOSITORIES] = repositories
                self.to_pull_request()
                self.server.lists[REPOSITORIES] = [REPOSITORY]
                self.later()
                self.assertEqual(self.linked(), [S, 'APPAI-457'])
                self.server.failing = {REPOSITORIES: 403}
                self.to_done()
                out = self.st('close', '--result', 'merged')
                self.assertIn(f'on the board: no link to {S}, APPAI-457: the repository is not linked', out)
                self.assertNotIn('no comment', out)

    # When nothing is asked ------------------------------------------------------------
    def test_nothing_is_written_while_a_person_has_the_story_in_refinement(self):
        for repositories in ([REPOSITORY], []):
            with self.subTest(repositories):
                self.setUp()
                self.server.lists[REPOSITORIES], self.server.failing = repositories, {LINK: 503, COMMENTS: 503}
                self.to_pull_request()
                self.server.failing = {}
                self.server.writes.clear()
                self.move(S, 'Refinement')
                self.assertIn("a person set it to 'Refinement'", self.later())   # it did not look before
                self.st('sync', code=11)
                self.server.seen.clear()
                self.later()
                self.assertEqual((self.server.seen, self.server.writes), ([], []))
                self.move(S, 'In Progress')
                self.st('sync')
                self.assertEqual((self.linked(), len(self.addresses())),
                                 ([S, 'APPAI-457'], 0) if repositories else ([], 1))

    def test_nothing_is_asked_while_auto_merge_is_on(self):
        self.server.failing = {LINK: 503}
        self.to_pull_request()
        self.to_gate()
        write_auto_merge(self.cfg, S, sha(20))
        self.server.failing = {}
        self.linked()
        self.server.seen.clear()
        self.later()
        self.st('docs', '--head', sha(21))      # it is on for the older head still
        self.assertEqual((self.server.seen, self.linked()), ([], []))
        self.merged = True
        self.st('merged')
        self.assertEqual(self.linked(), [S, 'APPAI-457'])


if __name__ == '__main__':
    unittest.main()
