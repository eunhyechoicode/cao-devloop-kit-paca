"""paca-receiver/start_draft.py against the stand-in for Paca of test_paca_api.py."""
import json
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'paca-receiver'))
import start_draft  # noqa: E402
from test_paca_api import CONDUCTOR, DANA, HELPER, KEY, STATUS, TYPE, PacaCase, task, uid  # noqa: E402

RAW = 'what Paca says of the error'


def block(kind, text='', *children, styles=(), **props):
    """As Paca's editor and its MCP server write one."""
    return {'id': 'b1', 'type': kind, 'props': dict(textColor='default', **props), 'children': list(children),
            'content': [{'type': 'text', 'text': text, 'styles': dict.fromkeys(styles, True)}] if text else []}


def heading(text, **more):
    return block('heading', text, level=2, **more)


def story(*criteria, goal=heading('Goal'), after=()):
    return [goal, block('paragraph', 'A private reason.'), heading('Acceptance criteria'),
            *(criteria or (block('bulletListItem', 'One\nand on.'), block('numberedListItem', 'Two.'))),
            heading('Out of scope'), block('paragraph', 'Nothing.'), *after, block('paragraph')]


class StartTest(PacaCase):
    def setUp(self):
        super().setUp()
        with open(os.path.join(ROOT, 'workplace.json')) as fh:
            shared = json.load(fh)['paca']
        self.conf = self.cfg['paca']
        self.conf.update(statuses=shared['statuses'], types=shared['types'], members={'conductor': CONDUCTOR},
                         accounts={'analyst': uid(44)})     # the account of HELPER
        self.draft = dict(task(20, 'Story', 'Refinement'), reporter_id=HELPER, description=story())
        self.server.tasks.append(self.draft)
        self.lines, self.ended = [], threading.Semaphore(0)

    def log(self, line):
        self.lines.append(line)
        self.ended.release()

    def start(self, key='DEV-20', seconds=20):
        answer = start_draft.start(self.cfg, key, 'chat', seconds, self.log)
        for word in (KEY, RAW, 'private reason', 'and on', 'Title'):
            self.assertNotIn(word, json.dumps(answer) + ''.join(self.lines))
        return answer

    def refused(self, point, *key, **more):
        self.assertEqual(self.start(*key), dict(result='refused', point=point, **more))
        self.assertIn(f'"point": "{point}"', self.lines[-1])

    def test_a_draft_is_started_with_one_change_and_a_comment(self):
        before = dict(self.draft)
        self.assertEqual(self.start(), {'result': 'started'})
        (*change, version), (*comment, _) = self.sent()
        self.assertEqual((change, version), (['PATCH', f'/tasks/{uid(120)}', {
            'status_id': STATUS['Todo'], 'assignee_ids': [CONDUCTOR]}], '"220"'))
        self.assertEqual(comment[:2], ['POST', f'/tasks/{uid(120)}/activities/comments'])
        for words in ('a chat with the Analyst', 'The Analyst reported that a person approved', 'No program checked'):
            self.assertIn(words, comment[2]['content']['text'])
        self.assertEqual(self.draft, dict(before, **change[2], version=221))
        self.assertEqual(self.lines, ['start of DEV-20 by chat: {"result": "started"}'])

    def test_each_point_that_keeps_a_draft_from_being_started(self):
        self.refused('project', 'OPS-20')
        self.refused('project', 'DEV-99', http=404)
        for account in ('', uid(41), uid(43), HELPER):      # nobody, a person, a service account, not its account's id
            self.conf['accounts']['analyst'] = account
            self.draft['reporter_id'] = {uid(41): DANA}.get(account, HELPER)
            self.refused('analyst')
        self.conf['accounts']['analyst'] = uid(44)
        good = dict(self.draft)
        for point, name, value in (
                ('type', 'task_type_id', TYPE['Task']), ('type', 'task_type_id', None),
                ('status', 'status_id', STATUS['Backlog']), ('status', 'status_id', STATUS['Todo']),
                ('assignee', 'assignee_ids', [CONDUCTOR]), ('reporter', 'reporter_id', DANA),
                ('reporter', 'reporter_id', None), ('form', 'description', None),
                ('form', 'description', story()[2:]), ('version', 'version', None)):
            self.draft.update(good, **{name: value})
            self.refused(point)
        self.assertEqual(self.sent(), [])

    def test_the_form_is_that_of_story_check_for_the_blocks_that_paca_keeps(self):
        point, code, goal = block('bulletListItem', 'One.'), block('codeBlock', 'ls'), heading('Goal')
        table = {'type': 'table', 'content': {'type': 'tableContent', 'rows': []}}
        link = {'type': 'checkListItem', 'content': [{'type': 'link', 'href': 'x', 'content': point['content']}]}
        for blocks in (story(), story(link), story(after=[heading('Notes'), table, code, point]),
                       story(block('bulletListItem', 'One', block('paragraph', 'and on.'))),
                       story(point, after=[block('paragraph', '## Acceptance criteria')])):
            self.assertTrue(start_draft.has_story_format(blocks), blocks)
        for blocks in (story(goal=block('paragraph', '## Goal')), story(goal=heading('Goal', styles=['bold'])),
                       story(goal=dict(goal, content=[dict(link['content'][0], content=goal['content'])])),
                       story(point, code), story(block('bulletListItem', 'One.', code)), story(point, table),
                       story(block('bulletListItem', 'One.', point)), story(point, block('bulletListItem')),
                       story(point, block('paragraph', '- Two.')), story(block('paragraph', 'It works.')),
                       '## Goal', {'text': '## Goal'}, [None], [{'type': 'heading'}], []):
            self.assertFalse(start_draft.has_story_format(blocks), blocks)

    def test_a_draft_that_changes_after_the_read_is_left_alone(self):
        members = start_draft.Paca.members

        def changes(paca):      # between the read of the draft and the one that the write begins with
            self.draft.update(version=225, description=None)
            return members(paca)
        with mock.patch.object(start_draft.Paca, 'members', changes):
            self.refused('changed', http=0)
        self.assertEqual(self.sent(), [])
        self.draft.update(description=story())
        self.server.meanwhile = lambda: self.draft.update(version=230)
        self.refused('changed', http=412)
        self.assertEqual([version for *_, version in self.sent()], ['"225"'])
        self.assertEqual((self.draft['status_id'], self.draft['assignee_ids']), (STATUS['Refinement'], []))

    def test_what_paca_refuses_and_what_is_not_known(self):
        self.answer_writes_with(403, {'success': False, 'error': RAW})
        self.refused('paca', http=403)
        self.server.instead = (503, RAW.encode())
        self.refused('paca', http=503)
        self.server.instead = None
        for status, answer in ((500, (500, {'success': False, 'error': RAW})), (0, (200, RAW.encode()))):
            self.answer_writes_with(*answer)
            self.assertEqual(self.start(), {'result': 'unknown', 'http': status})
            self.server.instead = None
        self.assertEqual([method for method, *_ in self.sent()], ['PATCH'] * 3)     # none twice, and no comment

    def test_a_comment_that_fails_leaves_the_story_started(self):
        def second():
            self.server.instead = (403, {'success': False, 'error': RAW}) if len(self.server.writes) == 2 else None
        self.server.meanwhile = second
        self.assertEqual(self.start(), {'result': 'started', 'record': 'missing', 'http': 403})
        self.assertEqual((self.draft['status_id'], len(self.sent())), (STATUS['Todo'], 2))

    def test_the_answer_when_the_time_runs_out(self):
        go = threading.Event()
        self.addCleanup(go.set)
        for name, told, at_last, writes in (
                ('members', {'result': 'refused', 'point': 'time'}, '"point": "time"', 0),
                ('set_status_and_assignees', {'result': 'unknown'}, '{"result": "started"}', 2),
                ('add_comment', {'result': 'started', 'record': 'missing'}, '{"result": "started"}', 2)):
            self.draft.update(status_id=STATUS['Refinement'], assignee_ids=[])
            self.server.writes.clear()
            self.lines.clear()
            go.clear()
            busy, work = threading.Event(), getattr(start_draft.Paca, name)

            def hangs(*args):
                busy.set()
                go.wait(20)
                return work(*args)
            with mock.patch.object(start_draft.Paca, name, hangs):
                self.assertEqual(self.start(seconds=0.5), told)
                self.assertTrue(busy.is_set())
                # One at a time: another one waits, and is given up.
                self.assertEqual(self.start('DEV-9', seconds=0.1), {'result': 'refused', 'point': 'time'})
                go.set()
                for _ in range(2):
                    self.assertTrue(self.ended.acquire(timeout=20))
            self.assertIn(at_last, self.lines[0])
            self.assertEqual(len(self.sent()), writes)


if __name__ == '__main__':
    unittest.main()
