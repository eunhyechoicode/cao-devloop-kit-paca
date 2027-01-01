"""commands/paca_mcp.py between a client and a stand-in for Paca's MCP server, with tests/helpers/paca.py for Paca
itself; and what the profiles of the seven roles say of it."""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

from shared.kit_folder import KIT_FOLDER
from shared.paca.mcp_tools import TOOLS
from setup.update.toml_text import toml_text
from shared.fill_templates import render, template_path
from shared.settings import PACA_VERSION, load
from shared.settings_check import check_settings
from shared.team.roles import ROLE_ORDER
from tests.helpers.paca import CONDUCTOR, DANA, DEVELOPER, HELPER, KEY, PROJECT, STATUS, TYPE, PacaCase, uid

ROOT = str(KIT_FOLDER)
# It lists tools as the real one does, more than the kit wants, answers a call with the key in the text, and keeps what
# reached it.
SERVER = '''#!%s
import json, os, sys
seen = open(%r, 'w')
print(json.dumps([sys.argv[1:], dict(os.environ)]), file=seen, flush=True)
print('a plugin prints', os.environ['PACA_API_KEY'], flush=True)
print('failed with', os.environ['PACA_API_KEY'], file=sys.stderr, flush=True)
for line in sys.stdin:
    asked = json.loads(line)
    print(line, end='', file=seen, flush=True)
    result = {'content': [{'type': 'text', 'text': 'done with ' + os.environ['PACA_API_KEY']}]}
    if asked['method'] == 'tools/list':
        result = {'tools': [{'name': n, 'description': 'd'} for n in %r]}
    print(json.dumps({'jsonrpc': '2.0', 'id': asked['id'], 'result': result}), flush=True)
'''
OTHERS = ['edit_doc', 'move_doc', 'delete_task', 'delete_doc', 'delete_task_link', 'update_task_status', 'plugin_echo']
IDS = {'projectId': PROJECT, 'taskId': uid(108)}
TODO, REFINEMENT = STATUS['Todo'], STATUS['Refinement']


class WrapperTest(PacaCase):
    def setUp(self):
        super().setUp()
        self.kit = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.kit)
        shutil.copy(os.path.join(ROOT, 'workplace.toml'), self.kit)
        self.seen, self.runner = os.path.join(self.kit, 'seen'), os.path.join(self.kit, 'runner')
        with open(self.runner, 'w') as fh:
            fh.write(SERVER % (sys.executable, self.seen, [*TOOLS, *OTHERS]))
        os.chmod(self.runner, 0o700)
        self.conf = dict(self.board('DEV', 8), mcp={'runner': self.runner})

    def start(self, **env):
        with open(os.path.join(self.kit, 'workplace.local.toml'), 'w') as fh:
            fh.write(toml_text({'paca': self.conf}))
        return subprocess.Popen([os.path.join(ROOT, 'bin', 'devloop'), 'paca_mcp'], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env=dict(os.environ, DEVLOOP_KIT=self.kit, **env))

    def run_wrapper(self, *messages, **env):
        with self.start(**env) as wrapper:
            out, err = wrapper.communicate(''.join(json.dumps(m) + '\n' for m in messages), 60)
        self.assertNotIn(KEY, out + err)
        return subprocess.CompletedProcess(wrapper.args, wrapper.returncode, out, err)

    def calls(self, *calls):
        """([the refusal of each call, None for one that was let through], [the calls that reached the server])."""
        res = self.run_wrapper(*({'jsonrpc': '2.0', 'id': i, 'method': 'tools/call',
                                  'params': {'name': name, 'arguments': args}} for i, (name, args) in enumerate(calls)))
        answers = {m['id']: m['result'] for m in map(json.loads, res.stdout.splitlines())}
        with open(self.seen) as fh:
            reached = [json.loads(line)['params'] for line in list(fh)[1:]]
        self.assertEqual(len(answers), len(calls), res.stderr)
        return ([answers[i]['content'][0]['text'] if answers[i].get('isError') else None for i in range(len(calls))],
                [(p['name'], p['arguments']) for p in reached])

    def test_only_the_tools_of_the_list_are_shown(self):
        res = self.run_wrapper({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
        [answer] = [json.loads(line) for line in res.stdout.splitlines()]
        self.assertEqual([t['name'] for t in answer['result']['tools']], list(TOOLS))
        self.assertEqual(answer['result']['tools'][0], {'name': 'list_tasks', 'description': 'd'})

    def test_a_call_of_any_other_tool_is_refused_and_the_server_not_asked(self):
        wanted = [(name, IDS) for name in OTHERS]
        refused, reached = self.calls(*wanted, ('get_task', IDS))
        self.assertEqual(refused, [f'REFUSED {n}: the conductor does not have this tool' for n in OTHERS] + [None])
        self.assertEqual(reached, [('get_task', IDS)])
        self.assertEqual(self.server.seen, [])      # and nothing was looked up for it

    def test_what_a_write_may_set(self):
        new, link = {'projectId': PROJECT, 'title': 't', 'statusId': TODO}, dict(IDS, targetTaskId=uid(109))
        fine = [
            ('update_task', dict(IDS, description='text')),
            ('update_task', dict(IDS, statusId=TODO, assigneeId=CONDUCTOR)),
            ('create_task', dict(new, description='d', typeId=TYPE['Story'], statusId=REFINEMENT)),
            ('create_task', dict(new, typeId=TYPE['Task'], parentTaskId=uid(108))),
            ('create_task', dict(new, typeId=TYPE['Story'], assigneeId=CONDUCTOR)),
            ('create_task', dict(new, parentTaskId=uid(108), assigneeId=DANA)),
            ('create_task_link', dict(link, linkType='blocks')), ('create_task_link', dict(link, linkType='relates_to')),
            ('add_task_comment', dict(IDS, content='c')), ('write_doc', {'projectId': PROJECT, 'path': 'a', 'content': 'c'})]
        self.assertEqual(self.calls(*fine), ([None] * len(fine), fine))

    def test_every_other_field_and_value_of_a_write_is_refused(self):
        new, link = {'projectId': PROJECT, 'title': 't', 'statusId': TODO}, dict(IDS, targetTaskId=uid(109))
        story = dict(new, typeId=TYPE['Story'], assigneeId=CONDUCTOR)
        draft = dict(IDS, statusId=TODO, assigneeId=CONDUCTOR)
        wrong = [('update_task', dict(args, **{field: 'x'}), f'{field} is not taken') for args in (
            dict(IDS, description='text'), draft) for field in (
            'title', 'typeId', 'parentTaskId', 'sprintId', 'importance', 'storyPoints', 'tags', 'startDate', 'dueDate',
            'customFields')]
        wrong += [('create_task', dict(new, **{field: 'x'}), f'{field} is not taken') for field in (
            'sprintId', 'importance', 'storyPoints', 'tags', 'startDate', 'dueDate', 'customFields')]
        wrong += [('create_task', {k: v for k, v in args.items() if k != 'statusId'}, 'statusId is missing') for args in (
            new, story, dict(new, parentTaskId=uid(108), assigneeId=DANA))]
        wrong += [
            ('update_task', IDS, 'description is missing'),
            ('update_task', dict(IDS, statusId=TODO), 'assigneeId is missing'),
            ('update_task', dict(IDS, assigneeId=CONDUCTOR), 'statusId is missing'),
            ('update_task', dict(draft, description='text'), 'description is not taken'),
            ('update_task', dict(draft, statusId=STATUS['Done']), 'statusId has to be the id of todo'),
            ('update_task', dict(draft, statusId=REFINEMENT), 'statusId has to be the id of todo'),
            ('update_task', dict(draft, assigneeId=DEVELOPER), 'assigneeId has to be the id of conductor'),
            ('update_task', dict(draft, assigneeId=DANA), 'assigneeId has to be the id of conductor'),
            ('update_task', dict(draft, assigneeId=None), 'assigneeId has to be the id of conductor'),
            ('create_task', dict(new, statusId=STATUS['Done']), 'statusId has to be the id of todo or refinement'),
            ('create_task', dict(story, statusId=REFINEMENT), 'assigneeId is not taken'),
            ('create_task', dict(new, assigneeId=CONDUCTOR), 'typeId is missing'),
            ('create_task', dict(story, typeId=TYPE['Bug']), 'typeId has to be the id of story'),
            ('create_task', dict(new, assigneeId=DANA), 'parentTaskId is missing'),
            ('create_task', dict(new, parentTaskId=uid(108), assigneeId=DEVELOPER), 'has to be the id of person'),
            ('create_task', dict(new, parentTaskId=uid(108), assigneeId=HELPER), 'has to be the id of person'),
            ('create_task_link', dict(link, linkType='duplicates'), 'linkType has to be blocks or relates_to')]
        refused, reached = self.calls(*(call[:2] for call in wrong))
        for (name, args, why), text in zip(wrong, refused):
            self.assertTrue((text or '').startswith(f'REFUSED {name}: '), (name, args, text))
            self.assertIn(why, text)
        self.assertEqual(reached, [])

    def test_the_board_is_read_once_for_each_call_that_needs_it_and_for_no_other(self):
        draft = ('update_task', dict(IDS, statusId=TODO, assigneeId=CONDUCTOR))
        self.calls(('update_task', dict(IDS, description='text')), ('get_task', IDS))
        self.assertEqual(self.server.seen, [])
        self.calls(draft)
        once = self.server.seen[:]
        self.assertEqual([once.count(read) for read in once], [1] * len(once))
        self.calls(draft, draft)      # who joined the project between the two counts for the second
        self.assertEqual(self.server.seen, once * 3)

    def test_without_the_ids_only_the_calls_that_need_them_are_refused(self):
        self.conf['statuses'] = {'todo': 'To do'}      # a name that the board does not have
        draft = ('update_task', dict(IDS, statusId=TODO, assigneeId=CONDUCTOR))
        others = [('update_task', dict(IDS, description='text')), ('get_task', IDS)]
        refused, reached = self.calls(draft, *others)
        self.assertIn("REFUSED update_task: the ids of the board cannot be read, so nothing was sent: paca 0: the "
                      "project has no status 'To do'", refused[0])
        self.assertEqual((refused[1:], reached), ([None, None], others))

    def test_the_key_reaches_the_server_in_its_environment_alone(self):
        text = f'my key is {KEY}'
        passed = {name: os.environ[name] for name in ('PATH', 'HOME')}
        passed.update((name, 'given') for name in (
            'TMPDIR', 'HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY', 'http_proxy', 'https_proxy', 'no_proxy', 'NODE_EXTRA_CA_CERTS'))
        kept = dict.fromkeys(('PACA_GATEWAY_URL', 'CAO_AUTH_LOCAL_TOKEN', 'SOME_TOKEN'), 'not for a plugin')
        res = self.run_wrapper({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {
            'name': 'add_task_comment', 'arguments': dict(IDS, content=text)}}, **passed, **kept)
        with open(self.seen) as fh:
            (argv, env), call = map(json.loads, fh)
        self.assertEqual(argv, ['-y', '@paca-ai/paca-mcp@0.24.0'])
        self.assertEqual({k: env[k] for k in env if k.startswith('PACA_')}, {
            'PACA_API_KEY': KEY, 'PACA_API_URL': self.conf['url'].rstrip('/'), 'PACA_PROJECT_ID': PROJECT})
        self.assertEqual(({name: env.get(name) for name in passed}, set(env) & set(kept)), (passed, set()))
        self.assertEqual(call['params']['arguments']['content'], 'my key is <key>')      # not even as a comment
        self.assertEqual(json.loads(res.stdout)['result']['content'][0]['text'], 'done with <key>')
        self.assertEqual(sorted(res.stderr.splitlines()), ['a plugin prints <key>', 'failed with <key>'])

    def test_a_bad_key_file_or_setting_starts_nothing(self):
        for change, words in ((lambda: self.write_key(KEY, 0o640), 'is open to group or others; it needs mode 0600'),
                              (lambda: self.write_key(''), 'does not hold one key'),
                              (lambda: os.remove(self.key_file), 'cannot read')):
            change()
            res = self.run_wrapper()
            self.assertEqual((res.returncode, res.stdout, os.path.exists(self.seen)), (1, '', False))
            self.assertIn('configuration_error: paca 0: ', res.stderr)
            self.assertIn(words, res.stderr)
        self.write_key(KEY)
        self.conf['project_id'] = ''      # without it the server would take a call for every project
        self.assertIn('not set: paca.project_id', self.run_wrapper().stderr)
        self.conf['mcp']['version'] = 'latest'
        self.assertIn('paca.mcp.version must be one exact version', self.run_wrapper().stderr)
        self.conf.update(project_id=PROJECT, enabled=False)
        self.assertIn('the board is switched off (paca.enabled)', self.run_wrapper().stderr)
        self.assertFalse(os.path.exists(self.seen))

    def test_it_ends_while_its_input_is_still_open(self):
        with self.start() as wrapper:                       # the client stops it
            print(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'}), file=wrapper.stdin, flush=True)
            wrapper.stdout.readline()
            wrapper.send_signal(signal.SIGINT)
            self.assertEqual(wrapper.wait(30), -signal.SIGINT)
        with open(self.runner, 'w') as fh:
            fh.write(f'#!{sys.executable}\nraise SystemExit(3)\n')
        with self.start() as wrapper:                       # the server ends
            self.assertEqual(wrapper.wait(30), 3)


class ProfileTest(unittest.TestCase):
    def head(self, cfg, role):
        """(the allowed tools, the MCP servers) in the head of a role's profile."""
        head = render(cfg, template_path(cfg, role), role).split('---')[1]
        tools, servers = head.split('allowedTools:\n')[1].split('mcpServers:\n')
        return re.findall(r'^  - "(.*)"$', tools, re.M), re.findall(r'^  (\S+):$', servers, re.M), servers

    def test_the_list_of_tools(self):
        self.assertEqual(TOOLS, (
            'list_tasks', 'get_task', 'get_task_by_number', 'search_tasks', 'list_task_links', 'list_task_activities',
            'list_docs', 'read_doc', 'search_docs', 'list_task_statuses', 'list_task_types', 'list_project_members',
            'create_task', 'update_task', 'create_task_link', 'add_task_comment', 'write_doc'))

    def test_only_the_conductor_has_the_board_and_only_with_the_board_on(self):
        cfg = load(ROOT)
        common = ['@builtin', 'fs_*', 'execute_bash', '@cao-mcp-server/send_message', '@cao-mcp-server/list_siblings',
                  'discovery']
        for on in (True, False):
            cfg['paca']['enabled'] = on
            for role in ROLE_ORDER:
                has = on and role == 'conductor'
                tools, names, servers = self.head(cfg, role)
                self.assertEqual(tools, common + [f'@paca/{tool}' for tool in TOOLS] * has, role)
                self.assertEqual(names, ['cao-mcp-server'] + ['paca'] * has, role)
                self.assertEqual(f"    command: {cfg['kit']}/bin/devloop\n    args: [paca_mcp]\n" in servers, has, role)
        self.assertEqual(len(ROLE_ORDER), 7)

    def test_the_package_has_one_exact_version(self):
        def errors(on=True, **mcp):
            cfg = load(ROOT)
            cfg['paca'].update(enabled=on, mcp=dict(cfg['paca']['mcp'], **mcp))
            return [e for e in check_settings(cfg)[0] if 'paca.mcp' in e]
        self.assertEqual(errors(), [])
        for version in ('latest', '^0.24.0', '~0.24.0', '0.24', '0.x', '>=0.24.0', '0.24.0 || 1', '*', '', None):
            self.assertEqual(errors(version=version),
                             ['paca.mcp.version must be one exact version, such as 0.24.0, no range and no tag '
                              '(workplace.toml)'], version)
            self.assertEqual(errors(on=False, version=version), [])
        for package in ('@paca-ai/paca-mcp@latest', '', '-p'):
            self.assertEqual(errors(package=package),
                             ["paca.mcp.package must be the package's name without a version (workplace.toml)"])
        self.assertEqual(errors(runner=''),
                         ['paca.mcp.runner must be the program that runs a package, such as npx (workplace.toml)'])
        cfg = load(ROOT)
        self.assertEqual('v' + cfg['paca']['mcp']['version'], PACA_VERSION)


if __name__ == '__main__':
    unittest.main()
