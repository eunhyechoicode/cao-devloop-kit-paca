"""The roles in setup/paca_policies/, filled by `devloop workplace policies`, against what the kit writes to the board.

The judge here is this repository's reading of Paca v0.24.0's source (services/api/internal: platform/authz/iam/eval.go,
match.go and authorizer.go, transport/http/middleware/authz_attrs.go, transport/http/router/router.go). It is not Paca,
and no Paca server has seen these files."""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

from shared.kit_folder import KIT_FOLDER as ROOT
from commands.gate.facts import board_differences
from commands.paca_mcp import refusal
from setup.update.toml_text import toml_text
from shared.settings import UUID
from tests.helpers.paca import CONDUCTOR, DANA, DEVELOPER, PROJECT, STATUS, TYPE, StandIn, member, task, uid
from tests.helpers.story import S, StoryCase, sha

ANALYST = uid(30)
CATEGORY = {'Refinement': 'refinement', 'Backlog': 'backlog', 'Todo': 'todo', 'In Progress': 'inprogress',
            'Review': 'inprogress', 'Done': 'done'}
ACTIONS = {'projects:read', 'project.members:read', 'tasks:read', 'tasks:write', 'tasks:comment', 'docs:read', 'docs:write',
           'views:read', 'git:read'}
# An attribute has any number of values. The first and the third hold when one of them fits, the others when none does.
OPERATORS = {'StringEquals': lambda got, want: any(v in want for v in got),
             'StringNotEquals': lambda got, want: not any(v in want for v in got),
             'StringLike': lambda got, want: any(like(w, v) for v in got for w in want),
             'StringNotLike': lambda got, want: not any(like(w, v) for v in got for w in want)}
KEYS = {'resource.id', 'task.status_category', 'task.assignee_id', 'task.reporter_id'}


def like(pattern, value):
    return bool(re.fullmatch(re.escape(pattern).replace(r'\*', '.*'), value))


def covers(pattern, resource):
    """A * at the end stands for any number of parts, also for none."""
    if pattern.endswith('/*'):
        return (resource + '/').startswith(pattern[:-1])
    return pattern == resource


def allowed(policy, action, resource, attrs):
    """Nothing is allowed that no statement allows. The files have no Deny, which the first test holds them to."""
    return any(action in s['actions'] and any(covers(r, resource) for r in s['resources'])
               and all(OPERATORS[op](attrs.get(key, []), want)
                       for op, keys in s.get('conditions', {}).items() for key, want in keys.items())
               for s in policy['statements'])


class Judged(StandIn):
    """The stand-in for Paca, which asks the judge first: the key is the conductor's."""

    def do_GET(self):
        if self.server.may('conductor', 'GET', self.route()[0]):
            return super().do_GET()
        self.answer(403, {'success': False, 'error_code': 'FORBIDDEN', 'error': 'insufficient permissions'})

    def write(self, path, body):
        self.server.for_team.append(self.server.may('team', self.command, path, body))
        if not self.server.may('conductor', self.command, path, body):
            return 403, 'FORBIDDEN'
        return super().write(path, body)


class PolicyCase(StoryCase):
    def setUp(self):
        super().setUp()
        members = self.server.lists['/members']
        members.append(member(ANALYST, 'service_account', '', 'Analyst'))
        self.account = {m['id']: m.get('service_account_id') or uid(900 + int(m['id'][-2:])) for m in members}
        self.accounts = {role: self.account[i] for role, i in self.cfg['paca']['members'].items()}
        self.kit = os.path.join(self.tmp.name, 'kit')
        shutil.copytree(os.path.join(ROOT, 'setup', 'paca_policies'), os.path.join(self.kit, 'setup', 'paca_policies'))
        shutil.copy(os.path.join(ROOT, 'workplace.toml'), self.kit)
        self.policies = self.fill(analyst=self.account[ANALYST])
        self.item(S)['reporter_id'] = DANA
        self.server.may, self.server.for_team = self.may, []
        self.server.RequestHandlerClass = Judged

    def command(self, **accounts):
        paca = {'project_id': PROJECT, 'members': self.cfg['paca']['members'], 'accounts': dict(self.accounts, **accounts)}
        with open(os.path.join(self.kit, 'workplace.local.toml'), 'w') as fh:
            fh.write(toml_text({'paca': paca}))
        return subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'devloop'), 'workplace', 'policies'],
                              capture_output=True, text=True, env=dict(os.environ, DEVLOOP_KIT=self.kit))

    def fill(self, **accounts):
        res = self.command(**accounts)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = {}
        for name in ('conductor', 'team'):
            with open(os.path.join(self.kit, 'state', 'paca-policies', name + '.json')) as fh:
                out[name] = json.load(fh)
        return out

    def attrs(self, item):
        """What the conditions see of a task, or of a request that makes one. An assignee and the reporter are
        members on the board, and accounts here."""
        found = {'resource.id': item.get('id'), 'task.reporter_id': self.account.get(item.get('reporter_id')),
                 'task.status_category': next((CATEGORY[n] for n, i in STATUS.items() if i == item.get('status_id')), None)}
        return {'task.assignee_id': [self.account[a] for a in item.get('assignee_ids', [])],
                **{key: [value] for key, value in found.items() if value}}

    def may(self, name, method, path, body=None):
        """Whether Paca would take the request from an account with this role. It asks for an action on the project or
        on the task; for a change of the attributes twice, before and after."""
        project, parts = f'project/{PROJECT}', path.strip('/').split('/')
        if parts[0] != 'tasks' or path == '/tasks':
            action = {'': 'projects:read', 'members': 'project.members:read', 'docs': 'docs:write', 'git': 'git:read'}.get(
                parts[0], 'tasks:write' if method == 'POST' else 'tasks:read')
            asked = [(action, project, {})]
            if method == 'POST':
                caller = CONDUCTOR if name == 'conductor' else DEVELOPER
                asked.append((action, project + '/task/*', self.attrs({'reporter_id': caller, **body})))
            if method == 'PUT':
                asked.append((action, project + '/doc/*', {}))
        else:
            ref = parts[2 if parts[1] == 'by-number' else 1]
            now = next(t for t in self.server.tasks if ref in (t['id'], str(t['task_number'])))
            action = ('tasks:read' if method == 'GET' else 'tasks:delete' if method == 'DELETE' else
                      'tasks:comment' if path.endswith('/comments') else 'tasks:write')
            asked = [(action, f"{project}/task/{now['id']}", self.attrs(now))]
            if method == 'PATCH':
                asked.append((action, asked[0][1], self.attrs({**now, **body})))
            if path.endswith('/links') and method == 'POST':
                asked.append(('tasks:read', f"{project}/task/{body['target_task_id']}", {}))
            if path.endswith('/git/change-requests'):
                asked.append(('git:read', project, {}))
        return all(allowed(self.policies[name], *one) for one in asked)


class FilledTest(PolicyCase):
    def test_the_files_have_the_form_that_paca_takes(self):
        for policy in self.policies.values():
            self.assertEqual((set(policy), policy['version']), ({'version', 'statements'}, '2026-10-01'))
            for s in policy['statements']:
                self.assertEqual((set(s) - {'conditions'}, s['effect']),
                                 ({'sid', 'effect', 'actions', 'resources'}, 'Allow'))
                self.assertLessEqual(set(s['actions']), ACTIONS)
                for resource in s['resources']:
                    self.assertTrue(covers(f'project/{PROJECT}/*', resource), resource)
                for op, keys in s.get('conditions', {}).items():
                    self.assertIn(op, OPERATORS)
                    self.assertLessEqual(set(keys), KEYS)
                    self.assertTrue(all(keys.values()), s['sid'])
                    if any(key.startswith('task.') for key in keys):
                        self.assertEqual(s['resources'], [f'project/{PROJECT}/task/*'])

    def test_every_role_names_the_accounts_of_the_whole_team_and_no_person(self):
        team, analyst = set(self.accounts.values()), self.account[ANALYST]
        self.assertEqual(len(team), 7)
        for policies, drafts in ((self.policies, {analyst}), (self.fill(), set())):
            for name, policy in policies.items():
                named = {m.group() for m in re.finditer(UUID, json.dumps(policy))}
                self.assertEqual(named, {PROJECT} | team | (drafts if name == 'conductor' else set()))
                self.assertNotIn('""', json.dumps(policy))
                lists = [set(s['conditions']['StringEquals']['task.assignee_id']) for s in policy['statements']
                         if 'task.assignee_id' in s.get('conditions', {}).get('StringEquals', {})]
                self.assertIn(team, lists)

    def test_an_id_that_is_missing_or_wrong_fills_nothing(self):
        shutil.rmtree(os.path.join(self.kit, 'state'))
        for role in self.accounts:
            res = self.command(**{role: ''})
            self.assertEqual((res.returncode, res.stderr), (1, f'configuration_error: empty: paca.accounts.{role}\n'))
        for wrong in ('secret', self.accounts['developer'], CONDUCTOR):     # the last one is an id of a member
            res = self.command(**{'filter': wrong})
            self.assertEqual(res.returncode, 1)
            self.assertIn('- paca.accounts.filter must be an account\'s id', res.stderr)
            self.assertNotIn('secret', res.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.kit, 'state')))

    def test_each_file_is_its_template_with_the_ids_in_it(self):
        of = {**self.accounts, 'analyst': self.account[ANALYST]}
        team = list(self.accounts)
        blanks = {'CONDUCTOR_ACCOUNT': ['conductor'], 'TEAM_ACCOUNTS': team, 'DRAFT_ACCOUNTS': ['conductor', 'analyst'],
                  'OTHER_ACCOUNTS': [*team[1:], 'analyst']}
        folder = os.path.join(self.kit, 'state', 'paca-policies')
        self.assertEqual(sorted(os.listdir(folder)), ['conductor.json', 'team.json'])
        for name in os.listdir(folder):
            with open(os.path.join(ROOT, 'setup', 'paca_policies', f'{name}.tmpl')) as fh:
                expected = fh.read().replace('{{PACA_PROJECT}}', PROJECT)
            for blank, agents in blanks.items():
                expected = expected.replace('{{%s}}' % blank, ', '.join(f'"{of[agent]}"' for agent in agents))
            with open(os.path.join(folder, name)) as fh:
                self.assertEqual(fh.read(), expected)

    def test_it_prints_the_role_of_each_file_whose_accounts_get_it_and_what_it_allows(self):
        folder = os.path.join(self.kit, 'state', 'paca-policies')
        self.assertEqual(self.command().stdout, f"""\
WROTE {folder}/conductor.json
  role: Board Write Permission
  accounts: devloop-conductor
  allows: reads the whole project, writes docs, and creates and changes drafts and the team's tasks
WROTE {folder}/team.json
  role: Board Read Permission
  accounts: devloop-developer, devloop-developer-hard, devloop-reviewer, devloop-reviewer-hard, devloop-filter, \
devloop-filter-hard
  allows: only reads the team's tasks outside Refinement
""")


class WriteTest(PolicyCase):
    """The scripts' own writes, through shared/paca/api.py: a refused one would stop the Story."""

    def subtask(self, key, reporter, **fields):
        self.add(key, **fields)
        self.item(key)['reporter_id'] = reporter

    def all_were_the_conductors(self):
        """The conductor's role allowed each write, and the role of the other six none of them."""
        self.assertEqual(self.server.for_team, [False] * len(self.server.writes))
        return self.written()

    def test_a_story_from_todo_to_done(self):
        self.open()
        self.subtask('APPAI-457', CONDUCTOR)
        self.subtask('APPAI-458', DANA, kind='Bug', status='Backlog')      # added by a person, for the team
        self.subtask('APPAI-459', CONDUCTOR, who=[DANA])
        self.st('sync')
        self.st('planned')
        self.do_task('APPAI-457', 10)
        self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk', '--ask', DANA)
        self.assertEqual(self.item(S)['assignee_ids'], [DANA, CONDUCTOR])
        self.st('resume', '--note', 'n', '--answered-in-chat')
        self.do_task('APPAI-458', 11)
        self.move('APPAI-459', 'Done')      # by Dana
        self.st('sync')
        self.st('pr', '--number', '7', '--head', sha(20))
        self.to_gate()
        self.assertEqual(board_differences(self.cfg, self.record()), [])      # it only reads, with the same key
        self.merged = True
        self.st('merged')
        self.st('result', '--tests', 'all pass')
        for step in ('field', 'comment'):
            self.st('reported', '--step', step)
        roles = ['developer', 'reviewer', 'filter']
        done = [[(key, 'In Progress'), *((key, r) for r in roles[:1]), (key, 'Review'), *((key, r) for r in roles[1:]),
                 (key, 'Done')] for key in ('APPAI-457', 'APPAI-458')]
        self.assertEqual(self.all_were_the_conductors(), [
            (S, 'In Progress'), *done[0], (S, 'HUMAN_DECISION: which disk'), (S, 'Dana', 'conductor'),
            (S, 'conductor'), *done[1], (S, 'Pull request: https://github.com/owner/repo/pull/7'), (S, 'Review'),
            (S, 'Done')])

    def test_a_subtask_that_paca_refuses_goes_on_when_a_person_puts_it_right(self):
        key = 'APPAI-457'
        nobody, todo = lambda: self.give(key), lambda: self.move(key, 'Todo')
        for fields, useless, right in ((dict(who=[ANALYST]), lambda: None, nobody),
                                       (dict(status='Refinement'), lambda: None, todo),
                                       (dict(who=[ANALYST], status='Refinement'), nobody, todo),
                                       (dict(who=[ANALYST], status='Refinement'), todo, nobody)):
            with self.subTest(fields):
                self.setUp()
                self.open()
                self.subtask(key, DANA, **fields)
                self.st('sync')
                self.st('planned')
                line = f"BOARD_REFUSED {key} was to have the status 'In Progress': paca 403: "
                self.assertIn(line, self.st('task', '--task', key, '--status', 'implementing', '--lane', 'normal',
                                            code=11))
                for change in (lambda: None, useless):
                    change()
                    before = dict(self.item(key))
                    out = self.st('resume', '--note', 'n', code=11)
                    self.assertIn(line, out)
                    self.assertIn(f'BLOCKED {S} reason=INFRASTRUCTURE', out)
                    self.assertIn('paca 403', self.record()['blocked']['note'])
                    self.assertEqual(self.item(key), before)
                right()
                self.written()
                self.assertNotIn('BOARD', self.st('resume', '--note', 'put right'))
                self.assertEqual(self.written()[0], (key, 'In Progress'))
                self.assertEqual((self.record()['blocked'], self.item(key)['assignee_ids']), (None, [DEVELOPER]))
                self.st('sync')
                self.assertTrue(self.next().startswith(f'NEXT {key} status=implementing'))

    def test_a_story_that_is_given_up(self):
        for moved in (False, True):      # a person may have put it into Refinement already
            with self.subTest(moved=moved):
                self.setUp()
                self.open()
                self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which disk', '--ask', DANA)
                self.server.for_team.clear()
                self.written()
                if moved:
                    self.move(S, 'Refinement')
                self.st('close', '--result', 'abandoned')
                self.assertEqual(self.all_were_the_conductors(), [
                    (S, 'The team gives this Story up. HUMAN_DECISION: which disk'), (S, 'conductor'),
                    *[(S, 'Refinement')] * (not moved)])
                self.assertEqual((self.status(), self.item(S)['assignee_ids']), ('Refinement', [CONDUCTOR]))


class RoleTest(PolicyCase):
    """Single requests on a board with work of the team (1 to 9) and of others (from 10 on)."""

    def setUp(self):
        super().setUp()
        self.server.tasks = [dict(task(n, kind, status, who), reporter_id=reporter) for n, kind, status, who, reporter in (
            (1, 'Story', 'Refinement', [], CONDUCTOR), (2, 'Story', 'Refinement', [], ANALYST),
            (3, 'Story', 'Todo', [CONDUCTOR], DANA), (4, 'Task', 'Todo', [], CONDUCTOR),
            (5, 'Task', 'In Progress', [DEVELOPER], DANA), (6, 'Story', 'Review', [DANA, CONDUCTOR], DANA),
            (10, 'Story', 'Refinement', [], DANA), (11, 'Story', 'Refinement', [DANA], DANA),
            (12, 'Task', 'Todo', [DANA], DANA), (13, 'Task', 'Todo', [DANA], CONDUCTOR),
            (14, 'Story', 'Refinement', [DEVELOPER], DANA))]

    def ask(self, name, args):
        """(what commands/paca_mcp.py says of the conductor's call, whether its role allows the request that Paca's MCP
        server makes of it), and never the role of the other six."""
        body = {field: args[arg] for arg, field in (
            ('title', 'title'), ('description', 'description'), ('typeId', 'task_type_id'), ('statusId', 'status_id'),
            ('parentTaskId', 'parent_task_id'), ('targetTaskId', 'target_task_id')) if arg in args}
        if 'assigneeId' in args:
            body['assignee_ids'] = [args['assigneeId']]
        method, path = {'create_task': ('POST', '/tasks'), 'update_task': ('PATCH', f"/tasks/{args.get('taskId')}"),
                        'create_task_link': ('POST', f"/tasks/{args.get('taskId')}/links"),
                        'add_task_comment': ('POST', f"/tasks/{args.get('taskId')}/activities/comments"),
                        'write_doc': ('PUT', '/docs/by-path')}[name]
        self.assertFalse(self.may('team', method, path, body), (name, args))
        return refusal({'name': name, 'arguments': args}, self.cfg), self.may('conductor', method, path, body)

    def writes_to(self, number):
        """The forms of commands/paca_mcp.py that write to a task that is there."""
        ref = {'taskId': uid(100 + number)}
        return [('update_task', dict(ref, description='text')),
                ('update_task', dict(ref, statusId=STATUS['Todo'], assigneeId=CONDUCTOR)),
                ('create_task_link', dict(ref, targetTaskId=uid(112), linkType='relates_to')),
                ('add_task_comment', dict(ref, content='c'))]

    def test_the_forms_of_the_filter_are_allowed_on_the_teams_work(self):
        new, todo = {'title': 't', 'statusId': STATUS['Todo']}, dict(parentTaskId=uid(103))
        for call in [('create_task', dict(new, statusId=STATUS['Refinement'], typeId=TYPE['Story'])),
                     ('create_task', dict(new, typeId=TYPE['Story'], assigneeId=CONDUCTOR)),
                     ('create_task', dict(new, **todo)), ('create_task', dict(new, **todo, assigneeId=DANA)),
                     ('write_doc', {'path': 'a', 'content': 'c'})] + [c for n in range(1, 7) for c in self.writes_to(n)]:
            self.assertEqual(self.ask(*call), (None, True), call)

    def test_what_the_filter_lets_through_and_the_role_does_not(self):
        for call in [c for n in range(10, 15) for c in self.writes_to(n)]:
            self.assertEqual(self.ask(*call), (None, False), call)
        self.policies = self.fill()             # without an Analyst its drafts are another's
        for call in self.writes_to(2):
            self.assertEqual(self.ask(*call), (None, False), call)

    def test_other_changes_that_no_role_allows(self):
        draft, story, new = uid(101), uid(103), {'title': 't', 'status_id': STATUS['Todo']}
        for method, path, body in (
                ('PATCH', f'/tasks/{draft}', {'reporter_id': DANA}),                       # a foreign reporter
                ('POST', '/tasks', dict(new, reporter_id=DANA)),
                ('POST', '/tasks', dict(new, reporter_id=DANA, assignee_ids=[CONDUCTOR])),
                ('POST', '/tasks', dict(new, reporter_id=DANA, status_id=STATUS['Refinement'])),
                ('POST', '/tasks', dict(new, reporter_id=DANA, status_id=STATUS['Refinement'], assignee_ids=[CONDUCTOR])),
                ('POST', '/tasks', dict(new, status_id=STATUS['Done'])),                   # new, and not in Todo
                ('POST', '/tasks', dict(new, status_id=STATUS['In Progress'], assignee_ids=[DEVELOPER])),
                ('POST', '/tasks', dict(new, assignee_ids=[DEVELOPER])),         # commands/story.py gives out the work
                ('POST', '/tasks', dict(new, assignee_ids=[ANALYST])),
                ('POST', '/tasks', {'title': 't'}),                                        # Paca's own default status
                ('PATCH', f'/tasks/{draft}', {'assignee_ids': [DANA]}),                    # a draft for a person
                ('PATCH', f'/tasks/{story}', {'assignee_ids': [DANA]}),                    # the team's, to a person alone
                ('PATCH', f'/tasks/{story}', {'status_id': STATUS['Refinement'], 'assignee_ids': []}),
                ('PATCH', f'/tasks/{uid(105)}', {'status_id': STATUS['Refinement']}),
                ('PATCH', f'/tasks/{uid(112)}', {'assignee_ids': [CONDUCTOR]}),            # a person's, to the team
                ('DELETE', f'/tasks/{draft}', None), ('DELETE', f'/tasks/{story}', None)):
            for name in self.policies:
                self.assertFalse(self.may(name, method, path, body), (name, method, path, body))

    def test_the_conductor_reads_every_task_and_the_others_none_in_refinement(self):
        for t in self.server.tasks:
            self.assertTrue(self.may('conductor', 'GET', f"/tasks/{t['id']}"))
            if t['status_id'] == STATUS['Refinement']:
                self.assertFalse(self.may('team', 'GET', f"/tasks/{t['id']}"))
        self.assertTrue(self.may('conductor', 'GET', '/tasks'))
        self.assertTrue(self.may('team', 'GET', f'/tasks/{uid(105)}'))
        for action, kind in (('docs:read', 'doc'), ('views:read', 'view')):      # a doc may be the note of a view
            self.assertTrue(allowed(self.policies['conductor'], action, f'project/{PROJECT}/{kind}/{uid(1)}', {}))

    def test_only_the_conductor_links_a_pull_request_and_only_to_the_teams_work(self):
        for name, number, taken in (('conductor', 3, True), ('conductor', 12, False), ('team', 3, False)):
            self.assertEqual(self.may(name, 'POST', f'/tasks/{uid(100 + number)}/git/change-requests', {}), taken)
        for name, taken in (('conductor', True), ('team', False)):
            self.assertEqual(self.may(name, 'GET', '/git/repositories'), taken)


if __name__ == '__main__':
    unittest.main()
