"""setup/check.py against the stand-in for Paca of tests/helpers/paca.py."""
import fcntl
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

from shared.kit_folder import KIT_FOLDER as ROOT
from setup.update.toml_text import toml_text
from setup.check import check
from tests.helpers.paca import CONDUCTOR, DANA, HELPER, KEY, PROJECT, PacaCase, member, task, uid
from tests.helpers.receiver import SECRET, certificate, settings
from shared.clock import utcnow
from shared.paca.api import PacaError
from shared.paca.story_numbers import StoryNumber
from shared.program_state import PACA_RECEIVER, PR_WATCH
from shared.settings import PACA_NAMES, UUID, load
from shared.settings_check import check_settings, errors_and_empty

NOT_LINKED = ('PULL_REQUESTS the repository is not linked in Paca: a Story gets a comment with the address of its pull '
              'request, and no link')


@unittest.skipUnless(shutil.which('openssl'), 'needs openssl to make a certificate')
class CheckTest(PacaCase):
    @classmethod
    def setUpClass(cls):
        cls.made = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.made)
        os.mkdir(os.path.join(cls.made, 'other'))
        for folder in (cls.made, os.path.join(cls.made, 'other')):
            certificate(folder)

    def setUp(self):
        """A project, settings and files that fit."""
        super().setUp()
        for name in ('cert_file', 'key_file'):
            shutil.copy(os.path.join(self.made, name), self.dir)
        self.write('secret_file', SECRET)
        with open(os.path.join(ROOT, 'workplace.toml'), 'rb') as fh:
            shared = tomllib.load(fh)
        self.shared = {name: shared[name] for name in ('paca', 'paca_receiver', 'team', 'watch')}
        self.conf = dict(shared['paca'], **self.board('DEV', 8))
        for role, member_id in self.conf['members'].items():
            self.show_name(member_id, f'devloop-{role}')
        self.receiver = dict(settings(self.dir)['paca_receiver'], port=9890)

    def write(self, name, text, mode=0o600):
        with open(os.path.join(self.dir, name), 'w') as fh:
            fh.write(text)
        os.chmod(os.path.join(self.dir, name), mode)

    def show_name(self, member_id, name):
        next(m for m in self.server.lists['/members'] if m['id'] == member_id)['full_name'] = name

    def check(self):
        """Without the lines about the programs, which have a test of their own."""
        return tuple([line for line in lines if not line.startswith('PROGRAM ')] for lines in self.check_all())

    def check_all(self):
        return check({'repo': 'acme/web', 'paca': self.conf, 'paca_receiver': self.receiver,
                      'team': self.shared['team'], 'watch': self.shared['watch'],
                      'state_dir': os.path.join(self.dir, 'state')})

    def found(self, *starts):
        """The check finds one line for each start, in this order, and no line holds a key or a secret."""
        lines, _ = self.check()
        self.assertEqual([line[:len(start)] for line, start in zip(lines, starts)], list(starts), lines)
        self.assertEqual(len(lines), len(starts), lines)
        for word in (KEY, SECRET):
            self.assertNotIn(word, ''.join(lines))
        return lines

    def run_it(self):
        """devloop check as a process: its exit status and its lines. It writes nothing."""
        for name, blocks in (('workplace.toml', {'repo': 'acme/web', **self.shared}),
                             ('workplace.local.toml', {'paca': self.conf, 'paca_receiver': self.receiver})):
            self.write(name, toml_text(blocks))
        before = sorted(os.walk(self.dir))
        res = subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'devloop'), 'check'], capture_output=True,
                             text=True, env=dict(os.environ, DEVLOOP_KIT=self.dir))
        self.assertEqual((sorted(os.walk(self.dir)), self.server.writes, res.stderr), (before, [], ''))
        return res.returncode, [line for line in res.stdout.splitlines() if not line.startswith('PROGRAM ')]

    def test_a_project_in_order(self):
        self.found()
        status, lines = self.run_it()
        self.assertEqual((status, lines[0], lines[1][:3], len(lines)), (0, NOT_LINKED, 'OK ', 2))

    def test_whether_pull_requests_are_linked_on_the_board_does_not_count(self):
        self.assertEqual(self.check(), ([], [NOT_LINKED]))
        self.server.lists['/git/repositories'] = [{'id': uid(71), 'host': 'github.com', 'full_path': 'Acme/Web'}]
        linked = ('PULL_REQUESTS the repository is linked in Paca: a pull request is linked to its Story and to each '
                  'subtask of the team')
        self.assertEqual(self.check(), ([], [linked]))
        status, lines = self.run_it()
        self.assertEqual((status, lines[0], lines[1][:3]), (0, linked, 'OK '))
        for refused, words in ((403, "the conductor's role in Paca lacks git:read: a Story gets a comment"),
                               (502, 'Paca does not tell whether the repository is linked: paca 502')):
            with mock.patch('setup.check.linked_repository_id', side_effect=PacaError(refused, 'refused')):
                lines, (line,) = self.check()
            self.assertEqual((lines, line[:14 + len(words)]), ([], f'PULL_REQUESTS {words}'))
        self.conf['enabled'] = False
        self.assertEqual(self.check(), ([], []))

    def test_a_program_that_is_dead_or_hangs_counts_and_no_other(self):
        watch, receiver = (os.path.join(self.dir, 'state', program.name) for program in (PR_WATCH, PACA_RECEIVER))
        never = 'PROGRAM devloop-{} was never started. services/{}/start.sh starts it'
        self.assertEqual(self.check_all(), ([], [NOT_LINKED, never.format('pr-watch', 'pr_watch'),
                                                 never.format('paca-receiver', 'paca_receiver')]))
        os.makedirs(watch)
        os.makedirs(receiver)
        with open(os.path.join(watch, 'watch.lock'), 'w') as lock:
            (dead,), _ = self.check_all()
            self.assertRegex(dead, '^PROGRAM devloop-pr-watch is dead: ')
            self.assertEqual(self.run_it(), (1, [NOT_LINKED, 'FOUND 1']))
            fcntl.flock(lock, fcntl.LOCK_EX)
            (hangs,), _ = self.check_all()
            self.assertRegex(hangs, '^PROGRAM devloop-pr-watch hangs: ')
            self.write(os.path.join(watch, 'heartbeat'), utcnow().isoformat())
            self.write(os.path.join(receiver, 'stopped_by_person'), '')
            lines, (_, runs, stopped) = self.check_all()
            self.assertEqual(lines, [])
            self.assertRegex(runs, '^PROGRAM devloop-pr-watch runs: ')
            self.assertRegex(stopped, '^PROGRAM devloop-paca-receiver does not run: a person stopped it at ')
        self.conf['enabled'] = False
        self.assertEqual([len(lines) for lines in self.check_all()], [1, 0])

    def test_everything_that_differs_is_listed_in_one_run(self):
        lists = self.server.lists
        lists['/task-statuses'] = [x for x in lists['/task-statuses'] if x['name'] not in ('Todo', 'Review')]
        lists['/task-statuses'].append({'id': uid(19), 'name': 'Done'})
        lists['/task-types'] = [x for x in lists['/task-types'] if x['name'] != 'Bug']
        self.server.prefix, self.server.version = 'OPS', 'dev'
        self.conf['members'].update({'reviewer': DANA, 'filter': uid(99)})
        self.write('secret_file', SECRET, 0o640)
        self.receiver['port'] = 0
        starts = ('SETTINGS paca_receiver.port', 'FILE paca_receiver.secret_file', "VERSION this Paca is 'dev'", 'PREFIX ',
                  'STATUSES paca.statuses.todo: the project has none', 'STATUSES paca.statuses.review: the project has none',
                  'STATUSES paca.statuses.done: the project has 2', 'TYPES paca.types.bug: the project has none',
                  'MEMBERS paca.members.reviewer ', 'MEMBERS paca.members.filter ')
        lines = self.found(*starts)
        for line, words in zip(lines[3:], ("'OPS'", 'has: Refinement, Backlog, In Progress, Done, Done', '', '', '', 'human',
                                           'no member')):
            self.assertIn(words, line)
        lines[0] = lines[0].replace('(workplace.toml)', '(workplace.local.toml)')       # the process has both files
        warning = ("WARN paca.members.reviewer: the agent's name is 'devloop-reviewer', "
                   "its display name in Paca is 'Dana Kim'")
        self.assertEqual(self.run_it(), (1, lines + [warning, NOT_LINKED, 'FOUND 10']))

    def test_the_display_names_have_to_begin_with_the_name_of_the_team(self):
        self.shared['team']['name'] = 'acme'
        self.show_name(self.conf['members']['filter-hard'], 'acme-filter-hard')
        status, lines = self.run_it()
        self.assertEqual((status, [line[:5] for line in lines]), (0, 6 * ['WARN '] + ['PULL_', 'OK no']))
        self.assertEqual(lines[0], "WARN paca.members.conductor: the agent's name is 'acme-conductor', "
                                   "its display name in Paca is 'devloop-conductor'")

    def test_another_display_name_is_a_warning_that_does_not_count(self):
        self.server.lists['/members'].append(member(uid(30), 'agent', 'analyst', 'Any name', 'Analyst'))
        self.conf['accounts']['analyst'] = uid(40)
        self.server.tasks.append(dict(task(20, 'Story', 'Refinement'), reporter_id=uid(30)))
        self.assertEqual(self.check(), ([], [NOT_LINKED]))
        self.show_name(self.conf['members']['filter-hard'], 'Second filter')
        warning = ("WARN paca.members.filter-hard: the agent's name is 'devloop-filter-hard', "
                   "its display name in Paca is 'Second filter'")
        self.assertEqual(self.check(), ([], [warning, NOT_LINKED]))
        status, lines = self.run_it()
        self.assertEqual((status, lines[:2], lines[2][:3], len(lines)), (0, [warning, NOT_LINKED], 'OK ', 3))
        self.conf['enabled'] = False
        self.assertEqual(self.check(), ([], []))
        self.conf.update(enabled=True, url='http://127.0.0.1:1')
        lines, warnings = self.check()
        self.assertEqual(([line[:20] for line in lines], warnings), (['PACA cannot be read,'], []))

    def test_what_the_role_of_the_conductor_does_not_allow(self):
        project, draft = f'project/{PROJECT}', f'project/{PROJECT}/task/{uid(120)}'
        again = 'run `bin/devloop workplace policies` and put the policy into Paca again'
        no_tasks = ("PERMISSIONS the conductor's role in Paca does not allow tasks:write on the project, so the "
                    f'conductor cannot create tasks: {again}')
        no_start = ("PERMISSIONS the conductor's role in Paca does not allow {} on a draft of the Analyst, so a draft "
                    f'cannot be started: {again}')
        self.server.refused_permissions = {('tasks:write', project)}
        self.assertEqual(self.check(), ([no_tasks], [NOT_LINKED]))      # without an Analyst nothing is said of drafts
        self.assertEqual(self.server.permission_checks, [[('tasks:write', project)]])

        self.conf['accounts']['analyst'] = uid(40)
        self.server.refused_permissions = set()
        not_checked = 'PERMISSIONS the start of a draft was not checked: '
        self.assertEqual(self.check()[1], [NOT_LINKED, not_checked + 'the project does not show the Analyst, the '
                                           'status Refinement or the type Story of the settings'])
        self.server.lists['/members'].append(member(uid(30), 'agent', 'analyst', 'Analyst', 'Analyst'))
        self.server.tasks += [dict(task(number, kind, status, assignees), reporter_id=reporter)
                              for number, kind, status, assignees, reporter in (
                                  (16, 'Story', 'Refinement', [CONDUCTOR], uid(30)), (17, 'Story', 'Todo', [], uid(30)),
                                  (18, 'Task', 'Refinement', [], uid(30)), (19, 'Story', 'Refinement', [], DANA))]
        no_draft = not_checked + 'the Analyst has no draft in Refinement that is assigned to nobody'
        self.assertEqual(self.check(), ([], [NOT_LINKED, no_draft]))
        status, lines = self.run_it()
        self.assertEqual((status, lines[:2], lines[2][:3]), (0, [NOT_LINKED, no_draft], 'OK '))

        self.server.tasks.append(dict(task(20, 'Story', 'Refinement'), reporter_id=uid(30)))
        self.assertEqual(self.check(), ([], [NOT_LINKED]))
        for action in ('tasks:write', 'tasks:comment'):
            self.server.refused_permissions = {(action, draft)}
            self.assertEqual(self.check(), ([no_start.format(action)], [NOT_LINKED]))
        self.assertEqual(self.run_it(), (1, [no_start.format('tasks:comment'), NOT_LINKED, 'FOUND 1']))

    def test_permissions_that_paca_does_not_tell(self):
        for status, words in ((404, 'the permissions cannot be read: paca 404'),
                              (502, 'cannot be read, so nothing more is compared: paca 502: away')):
            self.server.instead_of_permissions = (status, b'away')
            self.assertEqual(self.check()[1], [NOT_LINKED])
            self.found(f'PACA {words}')

    def test_drafts_that_paca_does_not_list(self):
        """Nothing is looked up again for them, so no id can come into the line, and the project is asked about all the
        same."""
        self.server.lists['/members'].append(member(uid(30), 'agent', 'analyst', 'Analyst', 'Analyst'))
        self.conf['accounts']['analyst'] = uid(40)
        self.server.lists['/tasks'] = None
        self.server.refused_permissions = {('tasks:write', f'project/{PROJECT}')}
        line, _ = self.found('PACA the drafts of the Analyst cannot be read: paca 404', 'PERMISSIONS ')
        self.assertNotRegex(line, UUID)
        for path in ('/members', '/task-statuses', '/task-types'):
            self.assertEqual([query.get('cursor') for query in self.asked(path)].count(None), 1, path)

    def test_the_analyst_is_an_agent_with_that_one_role(self):
        """The project has the agent HELPER with other roles all the time: only the one in the settings counts."""
        analyst = uid(30)
        self.server.lists['/members'].append(member(analyst, 'agent', 'analyst', 'Analyst', 'Analyst'))
        self.found()                                                    # the setting is empty, as it is shipped
        self.conf['accounts']['analyst'] = uid(40)
        self.found()
        for roles, has in ((('Admin', 'Analyst'), 'Admin, Analyst'), (('Editor',), 'Editor'), ((), 'none')):
            self.server.lists['/members'][-1] = member(analyst, 'agent', 'analyst', 'Analyst', *roles)
            line, = self.found('MEMBERS paca.accounts.analyst has to have ')
            self.assertIn(f"Paca's role Analyst and no other; it has: {has}. On the Team page", line)
        for account, what in ((uid(41), 'of the kind human'), (uid(43), 'of the kind service_account'),
                              (uid(99), 'no member of it'), (HELPER, 'no member of it')):       # the last: not its account's id
            self.conf['accounts']['analyst'] = account
            line, = self.found(f'MEMBERS paca.accounts.analyst has to be the account of an agent in the project; it is {what}')
            self.assertNotIn(account, line)
        self.conf['members']['filter'] = DANA
        self.found('MEMBERS paca.members.filter ', 'MEMBERS paca.accounts.analyst ')

    def test_a_custom_field_that_the_project_lacks_or_that_is_no_number_field(self):
        self.assertEqual(self.conf['custom_fields'], dict.fromkeys(StoryNumber, ''))        # as it is shipped
        self.found()
        self.assertEqual(self.asked('/custom-fields'), [])
        self.conf['custom_fields']['estimated_cost'] = 'cost'
        self.found()
        self.conf['custom_fields'].update(total_minutes='minutes', fix_rounds='risk')
        self.assertEqual(self.check()[0], [
            'CUSTOM_FIELDS paca.custom_fields.total_minutes: the project has no custom field with this key',
            'CUSTOM_FIELDS paca.custom_fields.fix_rounds: the custom field with this key is no number field'])
        del self.server.lists['/custom-fields']
        self.found('PACA the fields cannot be read: paca 404')

    def test_the_analyst_has_its_place_in_the_settings(self):
        for name in ('workplace.toml', 'workplace.local.example.toml'):
            with open(os.path.join(ROOT, name), 'rb') as fh:
                self.assertEqual(tomllib.load(fh)['paca']['accounts']['analyst'], '')
        self.conf['accounts']['analyst'] = 'x'
        self.assertEqual([line[:29] for line in errors_and_empty({'paca': self.conf}, 'paca')[0]],
                         ['paca.accounts.analyst must be'])

    def test_the_example_settings(self):
        """Each of its keys is a setting of the kit. The check names what a person did not replace or fill in, but for the
        paths; and what a later step of the set-up gives is no error, because `devloop workplace policies`
        has to run before."""
        def unknown(local, shared, at=''):
            return [name for key, value in local.items() for name in (
                [at + key] if key not in shared else unknown(value, shared[key], f'{at}{key}.') if isinstance(value, dict) else [])]

        def said():
            self.write('workplace.local.toml', toml_text(example))
            errors, warnings = check_settings(load(self.dir))
            return [line.split(' must be ')[0] for line in errors], [line for line in warnings if line.startswith('paca')]
        for name in ('workplace.toml', 'workplace.local.example.toml'):
            shutil.copy(os.path.join(ROOT, name), self.dir)
        with open(os.path.join(self.dir, 'workplace.toml'), 'rb') as shared, \
                open(os.path.join(self.dir, 'workplace.local.example.toml'), 'rb') as local:
            example = tomllib.load(local)
            self.assertEqual(unknown(example, tomllib.load(shared)), [])
        roles = PACA_NAMES['members']
        later = [f"paca is unfinished, empty: {', '.join(f'members.{role}' for role in roles)}",
                 'paca_receiver is unfinished, empty: address']
        self.assertEqual(said(), ([f'paca.{name}' for name in ('url', 'web_url', 'project_id', 'task_prefix')]
                                  + [f'paca.accounts.{role}' for role in roles], later))
        example['paca'].update(url='https://paca.example.com', web_url='', project_id=uid(1), task_prefix='DEV',
                               accounts={role: uid(n) for n, role in enumerate(roles, 40)})
        self.assertEqual(said(), ([], later))

    def test_an_empty_setting_has_one_line(self):
        self.conf.update(task_prefix='', statuses=dict(self.conf['statuses'], todo=''))
        self.conf['members']['filter'] = self.receiver['key_file'] = ''
        self.found('SETTINGS paca is unfinished, empty: task_prefix, statuses.todo, members.filter',
                   'SETTINGS paca_receiver is unfinished, empty: key_file')

    def test_the_files_of_the_receiver(self):
        secret = 'FILE paca_receiver.secret_file: '
        for text, mode, words in ((SECRET, 0o640, 'mode 0600'), (SECRET, 0o604, 'mode 0600'), (' \n', 0o600, 'is empty')):
            self.write('secret_file', text, mode)
            self.assertIn(words, self.found(secret)[0])
        self.write('secret_file', SECRET)
        self.receiver['start_secret_file'] = os.path.join(self.dir, 'start')
        self.assertIn('cannot read', self.found('FILE paca_receiver.start_secret_file: ')[0])
        self.write('start', 'its own')
        self.found()
        os.remove(os.path.join(self.dir, 'secret_file'))
        self.write('key_file', '\n')
        self.assertIn('is empty', self.found('FILE paca_receiver.key_file: ', secret + 'paca 0: cannot read')[0])
        os.remove(os.path.join(self.dir, 'cert_file'))
        self.assertIn('No such file', self.found('FILE paca_receiver.cert_file: ', 'FILE paca_receiver.key_file: ', secret)[0])
        self.write('secret_file', SECRET)
        self.receiver.update({name: os.path.join(self.made, *path, name)
                              for name, path in (('cert_file', ()), ('key_file', ('other',)))})
        self.found('FILE paca_receiver.cert_file and key_file: ')

    def test_the_file_with_the_address_of_the_webhook_for_alerts(self):
        line, address = 'FILE watch.notify_webhook_file: ', f'http://127.0.0.1:1/{SECRET}'
        self.shared['watch']['notify_webhook_file'] = os.path.join(self.dir, 'webhook')
        missing, = self.found(line + 'cannot read the file: No such file or directory')
        self.assertEqual(self.run_it(), (1, [missing, NOT_LINKED, 'FOUND 1']))
        self.conf['enabled'] = False
        self.assertEqual(self.check(), ([missing], []))
        self.conf['enabled'] = True
        for text, mode, words in ((address, 0o640, 'the file is open to group or others; it needs mode 0600'),
                                  (address, 0o604, 'the file is open to group or others; it needs mode 0600'),
                                  (' \n', 0o600, 'the file is empty')):
            self.write('webhook', text, mode)
            self.found(line + words)
        self.write('webhook', address)
        self.found()
        self.shared['watch']['notify_webhook_file'] = address       # in the wrong place
        self.found(line + 'cannot read the file: ')

    def test_without_paca_the_rest_is_listed(self):
        self.write('secret_file', '')
        self.server.version = 'v0.25.0'
        secret, version = 'FILE paca_receiver.secret_file: ', 'VERSION '
        self.server.key = 'another'
        self.found(secret, 'PACA refuses the key, ', version)
        self.server.instead = (502, b'<html>\n<p>away</p>\n</html>')
        self.found(secret, 'PACA cannot be read, so nothing more is compared: paca 502')
        self.assertEqual(self.run_it()[1][1:], ['PACA cannot be read, so nothing more is compared: paca 502: '
                                                '<html> <p>away</p> </html>', 'FOUND 2'])
        self.conf['url'] = 'http://127.0.0.1:1'
        self.assertIn('refused', self.found(secret, 'PACA cannot be read, ')[1])

    def test_one_part_that_cannot_be_read(self):
        del self.server.lists['/task-statuses']
        self.conf['members']['filter'] = DANA
        self.found('PACA the statuses cannot be read: paca 404', 'MEMBERS paca.members.filter ')
        self.server.instead = (403, {'success': False})
        self.found(*[f'PACA the {part} cannot' for part in ('version', 'prefix', 'statuses', 'types', 'members',
                                                            'permissions')])

    def test_a_key_in_the_wrong_place_is_not_printed(self):
        good, receiver = self.conf, self.receiver
        for name, value, lines in (('url', f'http://me:{SECRET}@127.0.0.1', ('SETTINGS paca.url', 'PACA cannot be read')),
                                   ('key_file', KEY, ('SETTINGS paca.key_file', 'PACA cannot be read')),
                                   ('task_prefix', KEY, ('SETTINGS paca.task_prefix', 'PREFIX ')),
                                   ('types', dict(good['types'], bug=KEY), ('TYPES paca.types.bug',)),
                                   ('types', [KEY], ('SETTINGS paca.types',)),
                                   ('accounts', dict(good['accounts'], analyst=KEY),
                                    ('SETTINGS paca.accounts.analyst', 'MEMBERS paca.accounts.analyst ')),
                                   ('custom_fields', dict(good['custom_fields'], fix_rounds=KEY),
                                    ('SETTINGS paca.custom_fields.fix_', 'CUSTOM_FIELDS paca.custom_fields.fix_')),
                                   ('members', {**good['members'], 'filter': [KEY]},
                                    ('SETTINGS paca.members.filter',))):
            self.conf = dict(good, **{name: value})
            self.found(*lines)
        self.conf = good
        for value in (SECRET, '/' + SECRET):
            self.receiver = dict(receiver, secret_file=value)
            self.found(*['SETTINGS paca_receiver.secret_file'] * (value == SECRET), 'FILE paca_receiver.secret_file: ')
        self.conf, self.receiver = dict(good, key_file='/' + KEY), dict(receiver, cert_file=f'/{SECRET}\\')
        lines = self.found('FILE paca_receiver.cert_file: No such file', 'PACA cannot be read')
        self.assertEqual(self.run_it(), (1, lines + ['FOUND 2']))
        self.conf, self.receiver = KEY, [SECRET]
        lines = self.found('SETTINGS paca must be', 'SETTINGS paca_receiver must be', 'PACA cannot be read')
        self.assertIn('not set: paca.url', lines[2])
