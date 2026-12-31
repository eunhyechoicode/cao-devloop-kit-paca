"""Stands in for the conductor in the loop of one Story: runs commands/story.py on the board, from start to gate."""
import contextlib
import io
import json
import os
import tempfile
import tomllib
from unittest import mock

from shared.kit_folder import KIT_FOLDER
from commands.story import main
from shared.paca.api import Paca
from shared.settings import load
from shared.team.roles import Provider
from tests.helpers.paca import DANA, STATUS, PacaCase, activity, member, task, uid

ROOT = str(KIT_FOLDER)
S = 'APPAI-456'
LEE = uid(41)


def sha(n):
    return f'{n:040x}'


class StoryCase(PacaCase):
    """Runs commands/story.py in this process against a fresh state folder."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        board, self.cfg = self.board('APPAI', 456), load(ROOT)
        with open(os.path.join(ROOT, 'workplace.toml'), 'rb') as fh:
            base = tomllib.load(fh)
        self.cfg.update({k: base[k] for k in ('paca', 'paca_receiver', 'merge_policy', 'limits', 'doc_tasks')})
        self.cfg['paca'].update(board)
        self.cfg['repo'], self.cfg['owner_login'] = 'owner/repo', 'owner'
        self.cfg['state_dir'] = os.path.join(self.tmp.name, 'state')
        self.cfg['conversation_folders'] = {provider: os.path.join(self.tmp.name, provider) for provider in Provider}
        self.merged = False

    def run_cli(self, *args, code=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                main(list(args), cfg=self.cfg, pull=self.pull)
                got = 0
            except SystemExit as exc:
                got = exc.code or 0
                if isinstance(got, str):
                    out.write(got)
                    got = 1
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def written(self):
        """What was written to the board since the last call: (task, its new status, whom it went to or the comment).
        Without the comment that says why the Story is stopped, which test_stop_reason_comment.py looks at."""
        words = {i: name for name, i in STATUS.items()}
        words.update({i: role for role, i in self.cfg['paca']['members'].items()}, **{DANA: 'Dana', LEE: 'Lee'})
        keys = {f"/tasks/{t['id']}": f"APPAI-{t['task_number']}" for t in self.server.tasks}
        out = [(keys[path], *(words[i] for value in body.values() for i in (value if isinstance(value, list) else [value])))
               if 'content' not in body else (keys[path.split('/activities')[0]], body['content']['text'])
               for _, path, body, _ in self.server.writes
               if not body.get('content', {}).get('text', '').startswith('The Story is stopped. ')]
        self.server.writes.clear()
        return out

    def st(self, cmd, *args, code=0):
        return self.run_cli(cmd, '--story', S, *args, code=code)

    def pull(self, number):
        return {'state': 'closed' if self.merged else 'open', 'merged': self.merged, 'head': {'sha': self.record()['pr_head']},
                'merge_commit_sha': sha(99), 'merged_at': '2026-12-16T00:00:00Z',
                'additions': 120, 'deletions': 45, 'changed_files': 6}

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

    def do_task(self, key, n, lane='normal'):
        self.st('task', '--task', key, '--status', 'implementing', '--lane', lane)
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

    def report(self):
        """The Result Summary of a merged Story, saved in both places: the Story is Done on the board then."""
        self.st('result', '--tests', 'all pass')
        for step in ('field', 'comment'):
            self.st('reported', '--step', step)
        self.assertEqual(self.status(), 'Done')

    def to_done(self):
        """From the open pull request to the Story that is Done on the board, all but the close."""
        self.to_gate()
        self.merged = True
        self.st('merged')
        self.report()


class OpenStoryCase(StoryCase):
    """A Story that is open, in a project with a second person, Lee; a person can be asked about it."""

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

    def give_up(self, code=0):
        return self.st('close', '--result', 'abandoned', code=code)


class TaskUnderWayCase(StoryCase):
    """A Story with one task under way on the board; Paca can refuse a write of one of its steps."""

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
