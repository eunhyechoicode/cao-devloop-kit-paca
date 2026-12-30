"""services/paca_receiver/start_by_comment.py: which comment on a draft starts it, against the stand-in for Paca of
tests/helpers/paca.py."""
import itertools
import os
import threading
import unittest
from unittest import mock

from services.paca_receiver.start_by_comment import start_by_comment
from services.paca_receiver.start_draft import Start
from shared.paca.api import Paca
from shared.store import Store
from tests.helpers.github import GitHub
from tests.helpers.paca import CONDUCTOR, DANA, HELPER, STATUS, TYPE, activity, block, member, uid
from tests.helpers.receiver import DraftCase, Killed, Passes
from tests.helpers.story import OpenStoryCase, S

LEE = uid(36)
MENTION = {'type': 'teamMention', 'props': {'id': uid(44), 'name': 'Helper', 'avatar': ''}}
IMAGE = {'id': 'b2', 'type': 'image', 'props': {'url': 'x', 'caption': ''}, 'children': []}
TABLE = {'id': 'b3', 'type': 'table', 'children': [], 'content': {'type': 'tableContent', 'rows': []}}


def text(words, **styles):
    return {'type': 'text', 'text': words, 'styles': styles}


def paragraph(*items):
    return [dict(block('paragraph'), content=list(items))]


class StartByCommentTest(DraftCase):
    def setUp(self):
        super().setUp()
        self.cfg['state_dir'] = os.path.join(self.dir, 'state')
        self.server.lists['/members'].append(member(LEE, 'human', 'lee', 'Lee Park'))
        self.store, self.comment_numbers = Store(self.cfg, 'devloop-paca-receiver'), itertools.count(300)

    def comment(self, content='start', author=DANA, number=20):
        """A new comment on DEV-<number>, and its id."""
        content = paragraph(text(content)) if isinstance(content, str) else content
        new = dict(activity(20, 'comment', author, 'Somebody', content), id=uid(next(self.comment_numbers)))
        self.server.activities.setdefault(number, []).insert(0, new)
        return new['id']

    def start(self, comment_id, task_id=uid(120)):
        """Each time with a store of its own, as after a restart."""
        start_by_comment(self.cfg, Store(self.cfg, 'devloop-paca-receiver'), task_id, comment_id)

    def to_refinement(self):
        self.draft.update(status_id=STATUS['Refinement'], assignee_ids=[])
        self.server.writes.clear()

    def comments_written(self):
        return [body['content']['text'] for method, _, body, _ in self.sent() if method == 'POST']

    def log_text(self):
        with open(self.store.path('log.md')) as fh:
            return fh.read()

    def new_log_lines(self):
        """The lines since the last call, without their times."""
        lines = [line.split(' UTC ')[-1] for line in self.log_text().splitlines()]
        os.remove(self.store.path('log.md'))
        return lines

    def nothing_happened(self, message=None):
        self.assertEqual(self.sent(), [], message)
        self.assertEqual(self.draft['status_id'], STATUS['Refinement'], message)

    def nothing_was_kept(self):
        self.assertFalse(os.path.exists(self.store.path('handled_comments.json')))

    def test_a_comment_of_a_person_starts_the_draft_and_the_record_names_it(self):
        comment_id = self.comment()
        self.start(comment_id)
        (*change, version), (*record, _) = self.sent()
        self.assertEqual((change, version), (['PATCH', f'/tasks/{uid(120)}', {
            'status_id': STATUS['Todo'], 'assignee_ids': [CONDUCTOR]}], '"220"'))
        self.assertEqual(record[:2], ['POST', f'/tasks/{uid(120)}/activities/comments'])
        self.assertIn(f'the comment {comment_id} on this Story, written by the member {DANA}',
                      record[2]['content']['text'])
        self.assertIn(f'start of {uid(120)} by comment: {{"result": "started"}}', self.log_text())

    def test_a_comment_after_it_does_not_hide_the_one_that_starts_the_draft(self):
        comment_id = self.comment()
        self.comment('thanks', author=LEE)
        self.start(comment_id)
        self.assertEqual([method for method, *_ in self.sent()], ['PATCH', 'POST'])
        self.assertIn(f'the comment {comment_id} on this Story, written by the member {DANA}',
                      self.comments_written()[0])

    def test_each_wording_fits(self):
        contents = ['start', 'start it', 'start this', 'start this draft', 'start this story', '/start', '시작', '시작해',
                    '시작해줘', '시작해 주세요', '진행해', '진행해줘', '진행해 주세요', 'START This  Draft', ' startit ', '시작해주세요!',
                    '진행해 줘...', 'Start !', {'text': 'Start it.'}, paragraph(MENTION, text(' start')),
                    paragraph(text(' '), MENTION, text(' '), text('시작해 '), text('주세요.'))]
        for content in contents:
            self.to_refinement()
            self.start(self.comment(content))
            self.assertEqual([method for method, *_ in self.sent()], ['PATCH', 'POST'], content)

    def test_anything_beside_the_wording_does_not_fit(self):
        start, link = text('start'), {'type': 'link', 'href': 'x', 'content': [text('start')]}
        task_reference = {'type': 'taskReference', 'props': {'id': uid(108), 'title': 'Log in', 'status': 'open'}}
        for content in (
                'start! it', 'start?', 'not yet', 'do not start', 'start it tomorrow', 'started', '!start', '시작하지 마',
                '@helper start', '.', {'text': 'start now'}, {'text': 'start', 'more': 'not yet'},
                paragraph(), paragraph(MENTION), paragraph(MENTION, text(' '), MENTION, text(' start')),
                paragraph(text('please '), MENTION, text(' start')), paragraph(start, text(' '), MENTION),
                paragraph(task_reference, text(' start')), paragraph(link), paragraph(start, link),
                paragraph(text('start', strike=True)), paragraph(start, text(' not', code=True)),
                *([block(kind, 'start')] for kind in ('heading', 'quote', 'codeBlock', 'bulletListItem',
                                                      'checkListItem')),
                [block('paragraph', 'start', block('paragraph', 'not yet'))], [block('paragraph', 'start', IMAGE)],
                *([block('paragraph', 'start'), more] for more in (block('paragraph', 'not yet'), block('paragraph'),
                                                                   IMAGE, TABLE)),
                [IMAGE], [TABLE], [IMAGE, block('paragraph', 'start')]):
            self.start(self.comment(content))
            self.nothing_happened(content)
        self.nothing_was_kept()

    def test_only_a_person_on_this_draft_starts_it(self):
        for author in (HELPER, CONDUCTOR, None, uid(99)):       # an agent, a service account, nobody, no member
            self.start(self.comment(author=author))
            self.nothing_happened(author)
        self.comment()      # this one would start it, but it is not the one that is asked for
        self.start(self.comment(number=8))      # it is on another task
        self.start(uid(999))
        self.nothing_happened()
        self.nothing_was_kept()

    def test_nothing_is_read_without_both_ids_and_the_analyst(self):
        comment_id = self.comment()
        self.start(None)
        self.start(comment_id, task_id=None)
        self.conf['accounts']['analyst'] = ''
        self.start(comment_id)
        self.assertEqual(self.server.seen, [])
        self.nothing_happened()
        self.nothing_was_kept()

    def test_two_starts_at_once_each_record_their_own_comment(self):
        other = dict(self.draft, id=uid(121), task_number=21)
        self.server.tasks.append(other)
        ids = {120: self.comment(), 121: self.comment(author=LEE, number=21)}
        both, met, members = threading.Barrier(2), set(), Paca.members

        def at_once(paca):      # each has read its comment, and neither draft is started
            if threading.current_thread() not in met:
                met.add(threading.current_thread())
                both.wait(20)
            return members(paca)
        with mock.patch.object(Paca, 'members', at_once):
            threads = [threading.Thread(target=self.start, args=(comment_id, uid(number)))
                       for number, comment_id in ids.items()]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(20)
        records = {path: body['content']['text'] for method, path, body, _ in self.sent() if method == 'POST'}
        self.assertEqual(len(records), 2)
        for number, author in ((120, DANA), (121, LEE)):
            self.assertIn(f'the comment {ids[number]} on this Story, written by the member {author}',
                          records[f'/tasks/{uid(number)}/activities/comments'])

    def one_comment_names(self, point):
        """A new comment of a person starts nothing: all that is written is one comment with this point."""
        self.server.writes.clear()
        comment_id = self.comment()
        self.start(comment_id)
        self.assertEqual([write[:2] for write in self.sent()],
                         [('POST', f'/tasks/{uid(120)}/activities/comments')], point)
        self.assertIn(f'not started by the comment {comment_id}: the check "{point}" failed',
                      self.comments_written()[0])

    def test_a_failed_check_is_named_once_on_the_draft(self):
        good = dict(self.draft)
        for point, name, value in (('assignee', 'assignee_ids', [DANA]), ('reporter', 'reporter_id', DANA),
                                   ('form', 'description', None), ('version', 'version', None)):
            self.draft.update(good, **{name: value})
            self.one_comment_names(point)
        self.draft.update(good)
        self.conf['accounts']['analyst'] = uid(45)      # no member of the project has this account
        self.one_comment_names('analyst')

    def test_a_comment_on_what_is_no_draft_is_handled_with_one_line_in_the_log(self):
        good = dict(self.draft)
        for reason, change in (("its type is 'Task'", {'task_type_id': TYPE['Task']}),
                               ("its status is 'In Progress'", {'status_id': STATUS['In Progress']}),
                               ('the conductor is among its assignees', {'assignee_ids': [DANA, CONDUCTOR]})):
            self.draft.update(good, **change)
            comment_id, not_kept = self.comment(), self.comment()
            self.start(comment_id)
            self.assertEqual(self.new_log_lines(),
                             [f'the comment {comment_id} starts nothing: DEV-20 is no draft, {reason}'])
            self.start(comment_id)
            self.assertEqual(self.new_log_lines(), [f'the comment {comment_id} was handled before'])
            with mock.patch.object(Store, 'write', side_effect=OSError(28, 'No space left on device')):
                self.start(not_kept)
            self.assertEqual(self.new_log_lines(), [
                f'the comment {not_kept} starts nothing, because it cannot be kept: No space left on device'])
            self.draft.update(good)     # a draft now, but the comment was for what it was before
            self.start(comment_id)
            self.nothing_happened(reason)
            self.new_log_lines()

    def test_a_board_without_the_status_todo_is_named_once_on_the_draft(self):
        statuses = self.server.lists['/task-statuses']
        self.server.lists['/task-statuses'] = [status for status in statuses if status['name'] != 'Todo']
        self.one_comment_names('paca')

    def test_a_draft_that_was_changed_meanwhile_is_named_once(self):
        def changes():
            self.server.meanwhile = lambda: None
            self.draft.update(version=230)
        self.server.meanwhile = changes
        self.start(self.comment())
        told, = self.comments_written()
        self.assertIn('the check "changed" failed', told)
        self.assertEqual([method for method, *_ in self.sent()], ['PATCH', 'POST'])
        self.assertEqual(self.draft['status_id'], STATUS['Refinement'])

    def test_a_write_with_an_unknown_outcome_is_no_failed_check(self):
        self.server.lose = lambda handler: handler.answer(500, {'success': False, 'error': 'down'})
        self.start(self.comment())
        self.assertEqual([method for method, *_ in self.sent()], ['PATCH'])     # a second write would be seen here
        self.assertIn('{"result": "unknown", "http": 500}', self.log_text())

    def test_a_refusal_that_cannot_be_told_is_in_the_log(self):
        self.draft['assignee_ids'] = [DANA]
        self.answer_writes_with(403, {'success': False, 'error': 'no'})
        self.start(self.comment())
        self.assertEqual(len(self.sent()), 1)
        self.assertIn('the comment that names the failed check is missing: paca 403', self.log_text())

    def test_the_start_is_waited_for_until_it_has_ended(self):
        busy, go, write = threading.Event(), threading.Event(), Paca.set_status_and_assignees
        self.addCleanup(go.set)

        def hangs(*args):
            busy.set()
            go.wait(20)
            return write(*args)
        with mock.patch.object(Paca, 'set_status_and_assignees', hangs):
            thread = threading.Thread(target=self.start, args=(self.comment(),))
            thread.start()
            self.assertTrue(busy.wait(20))
            thread.join(0.5)
            self.assertTrue(thread.is_alive())
            go.set()
            thread.join(20)
        self.assertEqual([method for method, *_ in self.sent()], ['PATCH', 'POST'])
        self.assertIn('{"result": "started"}', self.log_text())

    def test_one_comment_is_handled_once(self):
        first = self.comment()
        self.start(first)
        self.to_refinement()
        self.start(first)
        self.nothing_happened()
        second = self.comment()
        self.start(second)
        self.assertEqual(self.draft['status_id'], STATUS['Todo'])
        self.to_refinement()
        for comment_id in (first, second):
            self.start(comment_id)
        self.nothing_happened()
        self.draft['assignee_ids'] = [DANA]
        refused = self.comment()
        for _ in range(2):
            self.start(refused)
        self.assertEqual(len(self.sent()), 1)       # what failed is told once too

    def test_a_stop_before_the_write_leaves_the_comment_handled(self):
        comment_id = self.comment()
        with mock.patch.object(Start, 'run', side_effect=Killed), self.assertRaises(Killed):
            self.start(comment_id)
        self.start(comment_id)
        self.nothing_happened()

    def test_a_comment_that_cannot_be_kept_starts_nothing(self):
        comment_id, path = self.comment(), self.store.path('handled_comments.json')
        with mock.patch.object(Store, 'write', side_effect=OSError(28, 'No space left on device')):
            self.start(comment_id)
        with open(path, 'w') as fh:
            fh.write('["half')
        self.start(comment_id)
        self.nothing_happened()
        with open(path) as fh:
            self.assertEqual(fh.read(), '["half')

    def test_an_error_of_paca_while_the_comment_is_read_ends_the_call(self):
        comment_id = self.comment()
        self.server.instead = (503, b'down')
        self.start(comment_id)
        self.assertIn(f'the comment {comment_id} was not read, so it starts nothing: paca 503', self.log_text())
        self.nothing_happened()
        self.nothing_was_kept()

    def test_an_error_of_paca_while_the_task_is_read_gets_one_line_in_the_log(self):
        comment_id, read_task = self.comment(), Paca.task

        def fails(paca, ref):       # the comment was read before
            self.server.instead = (503, b'<html>\r\n  <h1>down</h1>\n\n</html>')
            return read_task(paca, ref)
        with mock.patch.object(Paca, 'task', fails):
            self.start(comment_id)
        self.assertEqual(self.new_log_lines(), [
            f'the task {uid(120)} was not read, so the comment {comment_id} starts nothing: '
            'paca 503: <html> <h1>down</h1> </html>'])
        self.server.instead = None
        self.start(comment_id)
        self.assertEqual(self.new_log_lines(), [f'the comment {comment_id} was handled before'])
        self.nothing_happened()


class AnswerToTheConductorTest(Passes, OpenStoryCase):
    """A Story in progress whose conductor has asked a person."""

    def test_an_answer_that_is_a_wording_gets_no_comment_and_the_conductor_is_told(self):
        self.gh = GitHub()
        self.cfg['paca']['accounts']['analyst'] = uid(44)
        self.ask()
        self.assertEqual(self.status(), 'In Progress')
        self.written()
        comment_id = self.comment(DANA, '진행해')
        start_by_comment(self.cfg, self.store, self.item(S)['id'], comment_id)
        self.look()
        self.assertEqual(self.written(), [])
        message, = self.cao.messages
        first, _, answer, *_ = message['message'].splitlines()
        self.assertEqual((first, answer), (f'DEVLOOP ANSWER story={S}', f'comment {comment_id}'))


if __name__ == '__main__':
    unittest.main()
