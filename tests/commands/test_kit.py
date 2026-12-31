"""leak_check, workplace rendering, and the story state machine (run through its CLI)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

from shared.kit_folder import KIT_FOLDER as ROOT
from shared.leaks import scan_text
from setup.update.toml_text import toml_text
from shared.fill_templates import render, template_path
from shared.settings import CLONE_ROLES, PACA_VERSION, deep_merge, load
from shared.settings_check import check_paca, check_receiver, check_settings, effort_errors
from tests.helpers.paca import PacaCase

SHA1, SHA2 = '1' * 40, '2' * 40


class LeakCheckTest(unittest.TestCase):
    # Built here from pieces: no file of the kit holds a complete-looking token.
    JWT_PART = 'eyJ' + 'A1b2' * 5
    TOKENS = [('github_token', prefix + '_' + 'A1b2' * 8) for prefix in ('ghp', 'gho', 'ghu', 'ghs', 'ghr', 'github_pat')]
    TOKENS.append(('jwt', '.'.join((JWT_PART, JWT_PART, 'sig'))))

    def test_clean_text(self):
        self.assertEqual(scan_text('npm test passed, see src/wallet.js:12 and /tmp/review.md'), [])
        self.assertEqual(scan_text('Co-Authored-By: Claude <noreply@anthropic.com>'), [])
        self.assertEqual(scan_text('1922440+someone@users.noreply.github.com'), [])
        self.assertEqual(scan_text('paca_receiver_settings_that_are_not_filled_in, and paca_3f9a7c01 as Paca lists a key'), [])

    def test_hits(self):
        cases = {
            'home_path': 'log at /home/alice/work/x',
            'private_ip': 'server 100.64.0.1:9889',
            'github_token': 'token ghs_' + 'A' * 30,
            'paca_key': 'the key is _paca_' + '3f9a7c01' * 8 + '_',
            'private_key': '-----BEGIN RSA PRIVATE KEY-----',
            'email': 'mail alice@company.io',
            'jwt': '.'.join((self.JWT_PART, self.JWT_PART, 'sig')),
        }
        for kind, text in cases.items():
            self.assertIn(kind, [k for k, _ in scan_text(text)], kind)
        self.assertEqual(scan_text('{"log": "x\\npaca_' + '3f9a7c01' * 8 + '"}'), [('paca_key', 1)])   # an n stands before it

    def test_a_token_is_found_whatever_stands_before_it(self):
        for kind, token in self.TOKENS:
            for before in ('', 'x', '7', 'TOKEN_', '{"log": "x\\n', '"', "'"):
                with self.subTest(token=token[:10], before=before):
                    self.assertEqual(scan_text(before + token), [(kind, 1)])

    def test_text_that_only_resembles_a_token_passes(self):
        for text in ('the prefixes ghp_, gho_, ghu_, ghs_, ghr_ and github_pat_', 'TOKEN_ghp_' + 'A1b2' * 4,
                     'xgithub_pat_' + 'A1b2' * 4, 'roughs_and_lengths_of_the_longest_words', 'laughs_' + 'a' * 19,
                     'keyJar.keyJson.value', self.JWT_PART, 'x' + self.JWT_PART + '.sig.',
                     '.'.join((self.JWT_PART, self.JWT_PART))):
            with self.subTest(text=text):
                self.assertEqual(scan_text(text), [])

    def test_the_matched_text_is_never_printed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'body.md')
            with open(path, 'w') as fh:
                fh.writelines(f'TOKEN_{token}\n' for _, token in self.TOKENS)
            run = subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'devloop'), 'leak_check', path],
                                 capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stderr), (1, ''))
        self.assertEqual(run.stdout.splitlines(),
                         [f'HIT {kind} {path} line={n}' for n, (kind, _) in enumerate(self.TOKENS, 1)])


class WorkplaceTest(unittest.TestCase):
    def setUp(self):
        self.kit = tempfile.mkdtemp()
        shutil.copy(os.path.join(ROOT, 'workplace.toml'), self.kit)
        shutil.copytree(os.path.join(ROOT, 'agents'), os.path.join(self.kit, 'agents'))
        with open(os.path.join(self.kit, 'workplace.local.toml'), 'w') as fh:
            fh.write(toml_text({'repo': 'acme/app', 'owner_login': 'acme-dev',
                                'clones': {'devloop-developer': '/srv/dev'}}))

    def tearDown(self):
        shutil.rmtree(self.kit)

    def test_merge_and_expand(self):
        cfg = load(self.kit)
        self.assertEqual(cfg['repo'], 'acme/app')
        self.assertEqual(cfg['team']['devloop-developer']['workdir'], '/srv/dev')
        self.assertEqual(cfg['team']['devloop-conductor']['workdir'], self.kit)
        self.assertEqual(cfg['team']['devloop-reviewer-hard']['model'], 'gpt-6.3-astra')

    def test_every_template_renders(self):
        cfg = load(self.kit)
        for role, spec in cfg['team'].items():
            text = render(cfg, template_path(cfg, role), role)
            self.assertIn(f"name: {spec['profile']}\n", text)
            self.assertIn(f"model: {spec['model']}", text)
            self.assertIn(f"provider: {spec['provider']}", text)
            self.assertNotIn('{{', text)
            self.assertEqual('**hard-lane ' in text, role.endswith('-hard'))
            self.assertIn(f'(role `{role}`) of a fixed', text)
            if role == 'devloop-conductor':      # its head names the board twice: in what it does and in what it can
                self.assertEqual(text.split('---')[1].count('of the Paca board'), 2)
            # Replying to the conductor is a message to a sibling: CAO requires the discovery grant.
            self.assertIn('"discovery"', text)

    def test_what_the_conductor_may_change_on_the_board(self):
        cfg = load(self.kit)
        for role in cfg['team']:
            text = ' '.join(render(cfg, template_path(cfg, role), role).split())
            for words in ('change only the Stories and drafts that you created or that were assigned to you',
                          'Never a draft that a person wrote', 'unless the user names it in chat to start',
                          'Paca does not enforce this for your account', '`KIT/bin/devloop paca_mcp`'):
                self.assertEqual(words in text, role == 'devloop-conductor', (role, words))

    def test_each_role_gets_its_own_effort(self):
        cfg = load(self.kit)
        text = {role: render(cfg, template_path(cfg, role), role) for role in cfg['team']}
        self.assertIn('claudeConfig:\n  effort: "medium"\n', text['devloop-developer'])
        self.assertIn('claudeConfig:\n  effort: "xhigh"\n', text['devloop-developer-hard'])
        self.assertIn('claudeConfig:\n  effort: "low"\n', text['devloop-filter'])
        self.assertIn('codexConfig:\n  model_reasoning_effort: "medium"\n', text['devloop-reviewer'])
        self.assertIn('codexConfig:\n  model_reasoning_effort: "high"\n', text['devloop-reviewer-hard'])
        front = text['devloop-conductor'].split('---')[1]
        self.assertNotIn('Config:', front)        # no effort set: the model's own default
        self.assertNotIn('\n\n', front)          # and no empty line where it would have been
        self.assertEqual(effort_errors(cfg), [])

    def test_an_unknown_effort_is_an_error(self):
        cfg = load(self.kit)
        cfg['team']['devloop-filter']['effort'] = 'ultra'
        cfg['team']['devloop-reviewer']['effort'] = 'ultra'      # Codex checks its own levels
        cfg['team']['devloop-developer']['effort'] = 'X-High'
        self.assertEqual(effort_errors(cfg), [
            f'team.{role}.effort must be "low", "medium", "high", "xhigh" or "max" for Claude Code, or empty '
            '(workplace.toml)'
            for role in ('devloop-developer', 'devloop-filter')])

    def test_settings_of_the_four_agent_team_are_named(self):
        cfg = load(self.kit)
        cfg['clones']['task_reviewer'] = '/srv/rev'
        cfg['checks']['task_review_1'] = 'devloop/review-1'
        del cfg['team']['devloop-filter-hard']
        errors = '\n'.join(check_settings(cfg)[0])
        self.assertIn('clones.task_reviewer is from an older kit: use clones.devloop-filter', errors)
        self.assertIn('checks.task_review_1 is from an older kit: use checks.task_filter (one review, then the filter)',
                      errors)
        self.assertIn('team.devloop-filter-hard is missing: it must be a table', errors)

    PACA = {'url': 'https://paca.example.org', 'project_id': '6d1f0c1e-0000-4000-8000-000000000001',
            'key_file': '/srv/paca.key', 'task_prefix': 'DEV',
            'members': {role: f'6d1f0c1e-0000-4000-8000-0000000001{i:02d}'
                        for i, role in enumerate(('devloop-conductor',) + CLONE_ROLES)}}

    def paca(self, **changes):
        cfg = load(self.kit)
        cfg['paca'] = deep_merge(deep_merge(cfg['paca'], self.PACA), changes)
        return check_paca(cfg)

    def test_paca_settings_that_are_not_filled_in_are_a_warning(self):
        errors, warnings = check_paca(load(self.kit))
        self.assertEqual((errors, len(warnings)), ([], 1))
        for name in ('url', 'project_id', 'key_file', 'task_prefix', 'members.devloop-filter-hard'):
            self.assertIn(name, warnings[0])
        self.assertEqual(self.paca(), ([], []))
        self.assertEqual(self.paca(statuses={'review': ''}), ([], ['paca is unfinished, empty: statuses.review']))

    def test_the_paca_prefix_has_one_to_ten_characters(self):
        for prefix in ('D', '7', 'ABCDEFGH10'):
            self.assertEqual(self.paca(task_prefix=prefix), ([], []))
        for prefix in ('ABCDEFGHI10', 'dev', 'DE-V', 'DEV\n', 7):
            self.assertEqual(self.paca(task_prefix=prefix),
                             (['paca.task_prefix must be one to ten capital letters and digits (workplace.toml)'], []))

    def test_a_malformed_paca_setting_is_an_error_that_does_not_repeat_it(self):
        for name, value in (('url', 'paca.example.org'), ('url', 'https://me:secret@paca.example.org'),
                            ('url', 'https://paca.example.org/?key=secret'), ('url', 'https://:123'),
                            ('url', 'https://paca.example.org:secret'), ('project_id', 'secret'),
                            ('key_file', 'secret')):
            errors, warnings = self.paca(**{name: value})
            self.assertEqual((len(errors), warnings), (1, []), value)
            self.assertIn(f'paca.{name} must be ', errors[0])
            self.assertNotIn('secret', errors[0])
        self.assertEqual(self.paca(members={'devloop-filter': 'secret'})[0],
                         ["paca.members.devloop-filter must be a member's id (a UUID in small letters) "
                          "(workplace.toml)"])
        for name in (['Bug'], '  '):
            self.assertEqual(self.paca(types={'bug': name})[0], ['paca.types.bug must be a name (workplace.toml)'])
        self.assertEqual(self.paca(version=PACA_VERSION)[0],
                         ['paca.version is from an older kit: use nothing in its place, delete it (workplace.toml)'])
        for url in ('http://127.0.0.1:3000', 'http://[::1]:3000/paca/', 'https://paca.example.org/sub'):
            self.assertEqual(self.paca(url=url), ([], []), url)

    def test_the_web_address_is_checked_and_may_stay_empty(self):
        for web in ('', 'https://board.example.org', 'http://127.0.0.1:3000/'):
            self.assertEqual(self.paca(web_url=web), ([], []), web)
        for web in ('board.example.org', 'https://me:secret@' + 'board.example.org',
                    'https://board.example.org/?key=secret', 'ftp://secret', 7):
            errors, warnings = self.paca(web_url=web)
            self.assertEqual((len(errors), warnings), (1, []), web)
            self.assertIn('paca.web_url must be an http(s) address', errors[0])
            self.assertNotIn('secret', errors[0])

    def test_the_link_that_opens_a_task_in_paca(self):
        def link(**paca):
            with open(os.path.join(self.kit, 'workplace.local.toml'), 'w') as fh:
                fh.write(toml_text({'paca': paca}))
            res = subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'devloop'), 'workplace', 'link', 'DEV-7'],
                                 capture_output=True, text=True, env=dict(os.environ, DEVLOOP_KIT=self.kit))
            self.assertEqual((res.returncode, res.stderr), (0, ''))
            return res.stdout.strip()
        api = 'https://api.example.org/'
        self.assertEqual(link(url=api), 'https://api.example.org/DEV-7')
        self.assertEqual(link(url=api, web_url='https://board.example.org'), 'https://board.example.org/DEV-7')
        for paca in ({}, {'url': api, 'enabled': False}, {'url': api, 'web_url': 'https://me:secret@' + 'board.example.org'}):
            self.assertRegex(link(**paca), '^NO_LINK ')
            self.assertNotIn('secret', link(**paca))

    def test_two_paca_settings_with_one_value(self):
        self.assertEqual(self.paca(statuses={'backlog': 'Todo'}, types={'bug': 'Task'},
                                   members={'devloop-reviewer': self.PACA['members']['devloop-developer']})[0],
                         ['paca.statuses: backlog, todo must differ from each other',
                          'paca.types: task, bug must differ from each other',
                          'paca.members: devloop-developer, devloop-reviewer must differ from each other'])

    def test_workplace_check_covers_paca(self):
        def check(paca):
            with open(os.path.join(self.kit, 'workplace.local.toml'), 'w') as fh:
                fh.write(toml_text({'paca': paca, 'paca_receiver': self.RECEIVER}))
            return subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'devloop'), 'workplace', 'check'],
                                  capture_output=True, text=True, env=dict(os.environ, DEVLOOP_KIT=self.kit))
        res = check(dict(self.PACA, key_file='~/paca.key', enabled=False))   # load() expands ~
        self.assertEqual((res.returncode, 'paca' in res.stdout), (0, False), res.stdout)
        wrong = {'task_prefix': 'ABCDEFGHI10', 'accounts': {'devloop-conductor': 'secret'}}
        res = check(dict(wrong, enabled=False))   # neither `open` nor the gate needs them then
        self.assertEqual((res.returncode, 'paca' in res.stdout), (0, False), res.stdout)
        res = check(wrong)
        self.assertEqual(res.returncode, 1)
        self.assertIn('ERROR paca.task_prefix', res.stdout)
        self.assertIn('WARN paca is unfinished', res.stdout)
        self.assertNotIn('paca_receiver', res.stdout)
        for paca, name in ((['secret'], 'paca'), (dict(self.PACA, statuses=['secret']), 'paca.statuses'),
                           (dict(self.PACA, key_file=99), 'paca.key_file')):
            res = check(paca)
            self.assertEqual((res.returncode, res.stderr), (1, ''))
            self.assertRegex(res.stdout, f'ERROR {name} must be an? ')
            self.assertNotIn('secret', res.stdout)

    RECEIVER = {'cert_file': '~/cert.pem', 'key_file': '~/key.pem', 'secret_file': '~/secret'}

    def receiver(self, **changes):
        with open(os.path.join(self.kit, 'workplace.local.toml'), 'w') as fh:
            fh.write(toml_text({'paca_receiver': dict(self.RECEIVER, **changes)}))
        cfg = load(self.kit)   # it expands ~
        found = check_receiver(cfg)
        for old, new in zip(found, check_settings(cfg)):
            self.assertEqual([x for x in new if 'paca_receiver' in x], old)   # check_settings() has them too
        return found

    def test_the_receiver_listens_on_this_machine_only_unless_a_setting_says_more(self):
        self.assertEqual(self.receiver(), ([], []))
        self.assertEqual(load(self.kit)['paca_receiver']['address'], '127.0.0.1')
        self.assertEqual(self.receiver(address='192.0.2.7'), ([], []))
        errors, _ = self.receiver(address='0.0.0.0')
        self.assertEqual(len(errors), 1)
        self.assertIn('every interface', errors[0])
        self.assertEqual(self.receiver(address='0.0.0.0', listen_on_every_interface='no')[0],
                         ['paca_receiver.listen_on_every_interface must be true or false (workplace.local.toml)'])
        self.assertEqual(self.receiver(address='0.0.0.0', listen_on_every_interface=True), ([], []))

    def test_receiver_settings_that_are_not_filled_in_are_a_warning(self):
        names = ['address', 'port', 'path', 'cert_file', 'key_file', 'secret_file', 'max_body_bytes', 'max_age_seconds',
                 'read_interval_seconds', 'open_within_seconds']
        self.assertEqual(self.receiver(**dict.fromkeys(names, '')),
                         ([], [f"paca_receiver is unfinished, empty: {', '.join(names)}"]))

    def test_a_malformed_receiver_setting_is_an_error_that_does_not_repeat_it(self):
        for name, values in (('address', ('secret', '0', '::', 7)), ('port', ('9890', 0, 65536, True)),
                             ('path', ('secret', '/paca?secret', '//secret', 7)), ('cert_file', ('secret', 7)),
                             ('key_file', ('secret', 7)), ('secret_file', ('secret', 7)),
                             ('start_secret_file', ('secret', 7)),
                             ('max_body_bytes', ('secret', 0, 1.5)), ('max_age_seconds', ('secret', -1)),
                             ('read_interval_seconds', ('secret', 0)), ('open_within_seconds', ('secret', 0)),
                             ('read_error_limit', ('secret', 0))):
            for value in values:
                errors, warnings = self.receiver(**{name: value})
                self.assertEqual((len(errors), warnings), (1, []), (name, value))
                self.assertIn(f'paca_receiver.{name} must be ', errors[0])
                self.assertNotIn('secret', errors[0].replace('secret_file', ''))
        self.assertEqual(self.receiver(start_secret_file='~/start'), ([], []))      # and without it: the tests above
        self.assertEqual(load(self.kit)['paca_receiver']['start_secret_file'], os.path.expanduser('~/start'))
        self.assertEqual(check_receiver({'paca_receiver': ['secret']})[0],
                         ['paca_receiver must be a table (workplace.toml)'])

    def test_a_block_that_the_kit_does_not_know_is_named(self):
        def check(local):
            with open(os.path.join(self.kit, 'workplace.local.toml'), 'w') as fh:
                fh.write(toml_text(local))
            res = subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'devloop'), 'workplace', 'check'],
                                 capture_output=True, text=True, env=dict(os.environ, DEVLOOP_KIT=self.kit))
            return res.returncode, [line for line in res.stdout.splitlines() if line.startswith('ERROR')]
        self.assertEqual(check({'_note': 'a comment'}), (0, []))
        code, errors = check({'other_board': {'enabled': 'secret'}, 'Paca': {}})
        self.assertEqual((code, len(errors)), (1, 2))
        for key, error in zip(('other_board', 'Paca'), errors):
            self.assertIn(f'ERROR {key} is no setting of this kit', error)
        self.assertNotIn('secret', ' '.join(errors))

    def run_it(self, *command):
        return subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'devloop'), *command], capture_output=True,
                              text=True, env=dict(os.environ, DEVLOOP_KIT=self.kit))

    def local(self, text):
        with open(os.path.join(self.kit, 'workplace.local.toml'), 'w') as fh:
            fh.write(text)

    def test_a_key_that_only_explains_is_left_out_at_every_depth(self):
        self.local('_note = "zq7"\n[_notes]\na = "zq7"\n[clones]\n_note = "zq7"\n[team]\n_note = "zq7"\n'
                   '[team.devloop-filter]\n_note = "zq7"\n[paca.mcp]\n_note = "zq7"\n')
        self.assertEqual(self.run_it('workplace', 'check').returncode, 0)
        shown = self.run_it('workplace', 'show').stdout
        self.assertEqual((json.loads(shown), 'zq7' in shown), (load(self.kit), False))
        for key in ('_note', 'team.devloop-filter._note'):
            self.assertEqual(self.run_it('workplace', 'get', key).stderr, f'no such key: {key}\n')

    def test_an_empty_effort_is_the_default_of_the_model(self):
        self.local('[team.devloop-filter]\neffort = ""\n[team.devloop-reviewer]\neffort = ""\n')
        cfg = load(self.kit)
        self.assertEqual(check_settings(cfg)[0], [])
        for role in ('devloop-filter', 'devloop-reviewer'):
            text = render(cfg, template_path(cfg, role), role)
            self.assertNotIn('Config:', text.split('---')[1])
            self.assertIn('effort model default', text)

    def test_what_uses_a_provider_refuses_an_unknown_one(self):
        self.local('[cao]\napi = "http://127.0.0.1:1"\n[team.devloop-filter]\nprovider = "claude"\n')  # no CAO is there
        profile = os.path.join(self.kit, 'agents', 'profiles', 'devloop-filter.md.tmpl')
        for command in (('team', 'render'), ('team', 'status'), ('agent_tools', 'show', '--role', 'devloop-conductor'),
                        ('workplace', 'render', profile, os.path.join(self.kit, 'out.md'), '--role', 'devloop-filter')):
            res = self.run_it(*command)
            self.assertEqual((res.returncode, res.stdout, res.stderr), (1, '', (
                'configuration_error:\n- team.devloop-filter.provider must be "claude_code" or "codex", not \'claude\' '
                '(workplace.local.toml)\n')), command)
        os.mkdir(os.path.join(self.kit, 'state'))
        with open(os.path.join(self.kit, 'state', 'team.json'), 'w') as fh:
            fh.write('{}')
        self.assertEqual(self.run_it('team', 'ids').stdout, '{}\n')      # it uses none


class SettingsTest(unittest.TestCase):
    def cfg(self):
        with open(os.path.join(ROOT, 'workplace.toml'), 'rb') as fh:
            cfg = tomllib.load(fh)
        cfg['conversation_folders'] = {'claude_code': '/a', 'codex': '/b'}      # load() makes such paths of ~/
        return cfg

    def errors(self, cfg):
        return ' '.join(check_settings(cfg)[0])

    def test_a_complete_setup_has_no_errors(self):
        self.assertEqual(check_settings(self.cfg())[0], [])

    def test_the_author_cannot_be_an_approver(self):
        cfg = self.cfg()
        cfg['merge_policy']['approvers'] = [cfg['owner_login']]
        self.assertIn('does not let an author approve', self.errors(cfg))

    def test_a_price_is_a_number_and_one_may_be_missing(self):
        cfg = self.cfg()
        self.assertEqual(cfg['model_prices'], [])
        cfg['model_prices'] = [{'model': 'a', 'input': 0, 'cache_write_5m': 1.5}]
        self.assertEqual(self.errors(cfg), '')
        for price, what in (({'model': 'a', 'input': '3'}, 'input must be a number from 0'),
                            ({'model': 'a', 'input': -1}, 'input must be a number from 0'),
                            ({'model': 'a', 'output': float('nan')}, 'output must be a number from 0'),
                            ({'model': 'a', 'inptu': 3}, 'inptu is no setting of this kit'),
                            ({'input': 3}, 'model is missing')):
            cfg['model_prices'] = [{'model': 'b'}, price]
            self.assertIn(f'model_prices number 2: {what}', self.errors(cfg))


class StoryTest(PacaCase):
    """The record itself, with the board off (tests/commands/story_commands/ covers it with the board on)."""

    def setUp(self):
        super().setUp()
        self.kit = tempfile.mkdtemp()
        shutil.copy(os.path.join(ROOT, 'workplace.toml'), self.kit)
        with open(os.path.join(self.kit, 'workplace.local.toml'), 'w') as fh:
            fh.write(toml_text({'paca': dict(self.board('K', 1), enabled=False),
                                'conversation_folders': {'claude_code': self.kit, 'codex': self.kit}}))
        self.env = dict(os.environ, DEVLOOP_KIT=self.kit)

    def tearDown(self):
        shutil.rmtree(self.kit)

    def story(self, *args, ok=True):
        res = subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'devloop'), 'story', *args],
                             capture_output=True, text=True, env=self.env)
        if ok is not None:
            self.assertEqual(res.returncode == 0, ok, res.stdout + res.stderr)
        return res

    def test_task_needs_the_review_and_the_filter_on_its_head(self):
        self.story('open', '--story', 'K-1', '--summary', 's', '--branch', 'story/k-1', '--base-sha', SHA1)
        self.story('add-task', '--story', 'K-1', '--task', 'K-2', '--summary', 't')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'review', '--base', SHA1, '--head', SHA2)
        refused = self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done', ok=False)
        self.assertIn('review, filter PASS missing', refused.stderr)
        early = self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'filter', ok=False)
        self.assertIn('the filter reads the review report: no review recorded', early.stderr)
        stale = self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'review', '--verdict', 'PASS',
                           '--head', SHA1, '--report', 'r', ok=False)
        self.assertIn('STALE', stale.stderr)
        self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'review', '--verdict', 'PASS',
                   '--head', SHA2, '--report', 'r')
        refused = self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done', ok=False)
        self.assertIn('filter PASS missing', refused.stderr)   # the review passed: the filter still has its say
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'filter')
        self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'filter', '--verdict', 'FAIL',
                   '--head', SHA2, '--report', 'f1')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done', ok=False)
        self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'filter', '--verdict', 'PASS',
                   '--head', SHA2, '--report', 'f2')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done')
        self.story('planned', '--story', 'K-1')
        self.assertEqual(self.story('next', '--story', 'K-1').stdout.strip(), 'ALL_DONE')

    def test_a_fix_after_review_needs_new_reviews(self):
        self.story('open', '--story', 'K-1', '--summary', 's', '--branch', 'b', '--base-sha', SHA1)
        self.story('add-task', '--story', 'K-1', '--task', 'K-2', '--summary', 't')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'review', '--base', SHA2, '--head', SHA1)
        for stage in ('review', 'filter'):
            self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', stage, '--verdict', 'PASS',
                       '--head', SHA1, '--report', 'r')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'fixing')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'review', '--head', SHA2)
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done', ok=False)

    def test_the_lane_names_who_gets_the_task(self):
        task = ('task', '--story', 'K-1', '--task', 'K-2', '--status')
        to = lambda res: res.stdout.split(' to=')[1].split()[0]
        self.story('open', '--story', 'K-1', '--summary', 's', '--branch', 'b', '--base-sha', SHA1)
        self.story('add-task', '--story', 'K-1', '--task', 'K-2', '--summary', 't')
        self.story('add-task', '--story', 'K-1', '--task', 'K-3', '--summary', 'u', '--lane', 'hard')
        self.story('planned', '--story', 'K-1')
        self.assertIn('K-2 has no lane yet', self.story(*task, 'implementing', ok=False).stderr)
        self.assertEqual(to(self.story(*task, 'implementing', '--lane', 'normal')), 'devloop-developer')
        self.story(*task, 'fixing', '--lane', 'hard', ok=False)      # the lane is chosen before the work starts
        self.assertEqual(to(self.story(*task, 'review', '--base', SHA1, '--head', SHA2)), 'devloop-reviewer')
        self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'review', '--verdict', 'FAIL',
                   '--head', SHA2, '--report', 'r')
        self.assertEqual(to(self.story(*task, 'filter')), 'devloop-filter')
        self.assertEqual(to(self.story(*task, 'fixing')), 'devloop-developer')
        self.assertEqual(to(self.story(*task, 'review', '--head', SHA1)), 'devloop-reviewer')  # one fix: still its lane
        self.assertEqual(to(self.story(*task, 'fixing')), 'devloop-developer')                     # its own developer
        self.assertEqual(to(self.story(*task, 'review', '--head', SHA2)), 'devloop-reviewer-hard')  # two fixes
        self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'review', '--verdict', 'PASS',
                   '--head', SHA2, '--report', 'r')
        self.story(*task, 'filter')
        self.assertIn('status=filter rounds=2 lane=normal to=devloop-filter-hard review=PASS',
                      self.story('next', '--story', 'K-1').stdout)
        self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'filter', '--verdict', 'PASS',
                   '--head', SHA2, '--report', 'r')
        self.story(*task, 'done')
        self.assertIn('K-3 status=todo rounds=0 lane=hard to=devloop-developer-hard',
                      self.story('next', '--story', 'K-1').stdout)
        data = json.loads(self.story('show', '--story', 'K-1').stdout)
        self.assertEqual([data['tasks'][0]['reviews'][s]['by'] for s in ('review', 'filter')],
                         ['devloop-reviewer-hard', 'devloop-filter-hard'])

    def test_round_limit(self):
        self.story('open', '--story', 'K-1', '--summary', 's', '--branch', 'b', '--base-sha', SHA1)
        self.story('add-task', '--story', 'K-1', '--task', 'K-2', '--summary', 't')
        for _ in range(3):
            self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'fixing')
        res = self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'fixing', ok=None)
        self.assertEqual(res.returncode, 4)
        self.assertIn('LIMIT_EXCEEDED task_review_rounds=4 limit=3', res.stdout)
        self.assertIn('BLOCKED K-1 reason=RETRY_LIMIT', res.stdout)
        self.assertEqual(self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'fixing', ok=None).returncode, 1)

    def test_a_persons_tasks(self):
        self.story('open', '--story', 'K-1', '--summary', 's', '--branch', 'b', '--base-sha', SHA1,
                   '--why', 'w', '--criterion', 'c1', '--criterion', 'c2')
        self.story('add-task', '--story', 'K-1', '--task', 'K-2', '--summary', 'approve the design', '--owner', 'human')
        self.story('add-task', '--story', 'K-1', '--task', 'K-3', '--summary', 'code')
        self.story('add-task', '--story', 'K-1', '--task', 'K-4', '--summary', 'check on a phone',
                   '--owner', 'human', '--after-merge')
        self.story('add-task', '--story', 'K-1', '--task', 'K-5', '--summary', 'x', '--after-merge', ok=False)
        self.story('planned', '--story', 'K-1')
        self.assertEqual(self.story('next', '--story', 'K-1').stdout.split()[:2], ['WAIT_HUMAN', 'K-2'])
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'implementing', ok=False)
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done')
        self.assertEqual(self.story('next', '--story', 'K-1').stdout.split()[:2], ['NEXT', 'K-3'])
        self.story('task', '--story', 'K-1', '--task', 'K-3', '--status', 'review', '--base', SHA2, '--head', SHA1)
        for stage in ('review', 'filter'):
            self.story('review', '--story', 'K-1', '--task', 'K-3', '--stage', stage, '--verdict', 'PASS',
                       '--head', SHA1, '--report', 'r')
        self.story('task', '--story', 'K-1', '--task', 'K-3', '--status', 'done')
        self.assertEqual(self.story('next', '--story', 'K-1').stdout.strip(), 'ALL_DONE')
        res = self.story('close', '--story', 'K-1', '--result', 'merged', ok=None)
        self.assertEqual((res.returncode, res.stdout.strip()), (5, 'HUMAN_OPEN K-4'))
        self.story('task', '--story', 'K-1', '--task', 'K-4', '--status', 'done')
        self.story('close', '--story', 'K-1', '--result', 'merged')
        data = json.loads(self.story('show', '--story', 'K-1').stdout)
        self.assertEqual((data['why'], data['criteria'], data['state']), ('w', ['c1', 'c2'], 'merged'))

    def test_ack_comment(self):
        self.story('open', '--story', 'K-1', '--summary', 's', '--branch', 'b', '--base-sha', SHA1)
        self.story('ack', '--story', 'K-1', '--note', 'read it', '--comment-id', '42')
        data = json.loads(self.story('show', '--story', 'K-1').stdout)
        self.assertEqual(data['acked_comments'], ['42'])


if __name__ == '__main__':
    unittest.main()
