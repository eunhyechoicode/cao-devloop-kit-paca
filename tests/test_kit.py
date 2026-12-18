"""leak_check, workplace rendering, and the story state machine (run through its CLI)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'bin'))
from leak_check import scan_text  # noqa: E402
import workplace  # noqa: E402

SHA1, SHA2 = '1' * 40, '2' * 40


class LeakCheckTest(unittest.TestCase):
    def test_clean_text(self):
        self.assertEqual(scan_text('npm test passed, see src/wallet.js:12 and /tmp/review.md'), [])
        self.assertEqual(scan_text('Co-Authored-By: Claude <noreply@anthropic.com>'), [])
        self.assertEqual(scan_text('1922440+someone@users.noreply.github.com'), [])

    def test_hits(self):
        cases = {
            'home_path': 'log at /home/alice/work/x',
            'private_ip': 'server 100.64.0.1:9889',
            'github_token': 'token ghs_' + 'A' * 30,
            'private_key': '-----BEGIN RSA PRIVATE KEY-----',
            'email': 'mail alice@company.io',
            'jwt': 'eyJhbGciOiJSUzI1NiJ9.eyJpc3MiOiIxMjM0NSJ9.sig',
        }
        for kind, text in cases.items():
            self.assertIn(kind, [k for k, _ in scan_text(text)], kind)


class WorkplaceTest(unittest.TestCase):
    def setUp(self):
        self.kit = tempfile.mkdtemp()
        shutil.copy(os.path.join(ROOT, 'workplace.json'), self.kit)
        shutil.copytree(os.path.join(ROOT, 'agents'), os.path.join(self.kit, 'agents'))
        with open(os.path.join(self.kit, 'workplace.local.json'), 'w') as fh:
            json.dump({'repo': 'acme/app', 'owner_login': 'acme-dev',
                       'clones': {'developer': '/srv/dev'},
                       'jira': {'headers_helper': '/srv/bin/auth'}}, fh)

    def tearDown(self):
        shutil.rmtree(self.kit)

    def test_merge_and_expand(self):
        cfg = workplace.load(self.kit)
        self.assertEqual(cfg['repo'], 'acme/app')
        self.assertEqual(cfg['team']['developer']['workdir'], '/srv/dev')
        self.assertEqual(cfg['team']['conductor']['workdir'], self.kit)
        self.assertEqual(cfg['team']['codex_reviewer']['model'], 'gpt-6.3-astra')

    def test_every_template_renders(self):
        cfg = workplace.load(self.kit)
        for role, spec in cfg['team'].items():
            text = workplace.render(cfg, os.path.join(self.kit, 'agents', f"{spec['profile']}.md.tmpl"), role)
            self.assertIn(f"model: {spec['model']}", text)
            self.assertIn(f"provider: {spec['provider']}", text)
            self.assertNotIn('{{', text)
            # Replying to the conductor is a message to a sibling: CAO requires the discovery grant.
            self.assertIn('"discovery"', text)
        conductor = workplace.render(cfg, os.path.join(self.kit, 'agents', 'devloop_conductor.md.tmpl'), 'conductor')
        self.assertIn('headersHelper: /srv/bin/auth', conductor)
        self.assertIn('"@atlassian"', conductor)

    def test_each_role_gets_its_own_effort(self):
        cfg = workplace.load(self.kit)
        text = {role: workplace.render(cfg, os.path.join(self.kit, 'agents', f"{spec['profile']}.md.tmpl"), role)
                for role, spec in cfg['team'].items()}
        self.assertIn('claudeConfig:\n  effort: "xhigh"\n', text['developer'])
        self.assertIn('claudeConfig:\n  effort: "low"\n', text['task_reviewer'])
        self.assertIn('codexConfig:\n  model_reasoning_effort: "xhigh"\n', text['codex_reviewer'])
        front = text['conductor'].split('---')[1]
        self.assertNotIn('Config:', front)        # no effort set: the model's own default
        self.assertNotIn('\n\n', front)          # and no empty line where it would have been
        self.assertEqual(workplace.effort_problems(cfg), [])

    def test_every_role_is_told_to_keep_the_change_small(self):
        cfg = workplace.load(self.kit)
        text = {role: workplace.render(cfg, os.path.join(self.kit, 'agents', f"{spec['profile']}.md.tmpl"), role)
                for role, spec in cfg['team'].items()}
        self.assertIn('**Keep it small.**', text['developer'])
        for role in ('task_reviewer', 'codex_reviewer'):
            self.assertIn('**Hold the change to what the task asks.**', text[role])
        self.assertIn('Keep the work as small as the Story asks.', text['conductor'])

    def test_an_unknown_effort_is_an_error(self):
        cfg = workplace.load(self.kit)
        cfg['team']['task_reviewer']['effort'] = 'ultra'
        cfg['team']['codex_reviewer']['effort'] = 'ultra'      # Codex checks its own levels
        cfg['team']['developer']['effort'] = 'X-High'
        self.assertEqual(workplace.effort_problems(cfg), [
            "team.developer.effort: 'X-High' is not a level such as low, medium, high or xhigh",
            "team.task_reviewer.effort: 'ultra'; Claude Code knows low, medium, high, xhigh, max"])

    def test_jira_can_be_disabled(self):
        with open(os.path.join(self.kit, 'workplace.local.json'), 'w') as fh:
            json.dump({'jira': {'enabled': False}}, fh)
        cfg = workplace.load(self.kit)
        text = workplace.render(cfg, os.path.join(self.kit, 'agents', 'devloop_conductor.md.tmpl'), 'conductor')
        self.assertNotIn('atlassian', text)


class StoryTest(unittest.TestCase):
    """The record itself, with Jira off (tests/test_jira_flow.py covers it with Jira on)."""

    def setUp(self):
        self.kit = tempfile.mkdtemp()
        shutil.copy(os.path.join(ROOT, 'workplace.json'), self.kit)
        with open(os.path.join(self.kit, 'workplace.local.json'), 'w') as fh:
            json.dump({'jira': {'enabled': False}}, fh)
        self.env = dict(os.environ, DEVLOOP_KIT=self.kit)

    def tearDown(self):
        shutil.rmtree(self.kit)

    def story(self, *args, ok=True):
        res = subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'story.py'), *args],
                             capture_output=True, text=True, env=self.env)
        if ok is not None:
            self.assertEqual(res.returncode == 0, ok, res.stdout + res.stderr)
        return res

    def test_task_needs_both_reviews_and_the_filter_on_its_head(self):
        self.story('open', '--story', 'K-1', '--summary', 's', '--branch', 'story/k-1', '--base-sha', SHA1)
        self.story('add-task', '--story', 'K-1', '--task', 'K-2', '--summary', 't')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'review1', '--base', SHA1, '--head', SHA2)
        self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'review1', '--verdict', 'PASS',
                   '--head', SHA2, '--report', 'r1')
        refused = self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done', ok=False)
        self.assertIn('review2, filter PASS missing', refused.stderr)
        early = self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'filter', ok=False)
        self.assertIn('the filter reads both reports: review2 not recorded', early.stderr)
        stale = self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'review2', '--verdict', 'PASS',
                           '--head', SHA1, '--report', 'r2', ok=False)
        self.assertIn('STALE', stale.stderr)
        self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'review2', '--verdict', 'PASS',
                   '--head', SHA2, '--report', 'r2')
        refused = self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done', ok=False)
        self.assertIn('filter PASS missing', refused.stderr)   # both passed: the filter still has its say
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
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'review1', '--base', SHA2, '--head', SHA1)
        for stage in ('review1', 'review2'):
            self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', stage, '--verdict', 'PASS',
                       '--head', SHA1, '--report', 'r')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'fixing')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'review1', '--head', SHA2)
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done', ok=False)

    def test_round_limit(self):
        self.story('open', '--story', 'K-1', '--summary', 's', '--branch', 'b', '--base-sha', SHA1)
        self.story('add-task', '--story', 'K-1', '--task', 'K-2', '--summary', 't')
        for _ in range(3):
            self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'fixing')
        res = self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'fixing', ok=None)
        self.assertEqual(res.returncode, 4)
        self.assertIn('LIMIT_EXCEEDED task_review_rounds=4 limit=3', res.stdout)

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
        self.story('task', '--story', 'K-1', '--task', 'K-3', '--status', 'review1', '--base', SHA2, '--head', SHA1)
        for stage in ('review1', 'review2', 'filter'):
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


class PlaybookTest(unittest.TestCase):
    """The playbooks are the agents' program: what they name has to exist."""

    def setUp(self):
        self.text = {}
        for folder, name in (('playbooks', n) for n in os.listdir(os.path.join(ROOT, 'playbooks'))):
            with open(os.path.join(ROOT, folder, name)) as fh:
                self.text[name] = fh.read()

    def flags(self, parser):
        import argparse
        out = {}
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for name, sub in action.choices.items():
                    out[name] = {o for a in sub._actions for o in a.option_strings}
        return out

    def test_every_story_command_and_flag_exists(self):
        import story
        known, seen = self.flags(story.parser()), set()
        text = self.text['conductor.md'].replace('\\\n', ' ')
        for cmd, rest in re.findall(r'story\.py ([a-z-]+)([^`\n,─]*)', text):
            self.assertIn(cmd, known)
            seen.add(cmd)
            for flag in re.findall(r'(?<![\w<-])--[a-z-]+', rest.split('#')[0]):
                self.assertIn(flag, known[cmd], f'story.py {cmd} {flag}')
        self.assertEqual(set(known) - seen - {'show', 'list', 'human', 'describe'}, set())

    def test_every_gate_answer_and_stop_reason_is_explained(self):
        from flow import REASONS
        from merge_gate import EXIT
        for word in list(EXIT) + list(REASONS):
            self.assertIn(word, self.text['conductor.md'])

    def test_every_hold_reason_is_explained(self):
        with open(os.path.join(ROOT, 'bin', 'merge_gate.py')) as fh:
            code = fh.read()
        for name in set(re.findall(r"hold\.append\(f?['\"]([a-z_]+)", code)):
            if name not in ('human_task_open', 'task_not_done', 'story_has_no_tasks'):   # `next` covers these
                self.assertIn(name, self.text['conductor.md'], name)

    def test_every_next_step_and_sync_line_is_explained(self):
        with open(os.path.join(ROOT, 'bin', 'flow.py')) as fh:
            code = fh.read()
        words = set(re.findall(r"return '([A-Z_]{4,})', ", code)) | set(re.findall(r"f['\"]([A-Z_]{6,}) \{", code))
        self.assertGreater(len(words), 20)
        for word in words:
            self.assertIn(f'`{word}', self.text['conductor.md'], word)

    def test_every_watch_event_is_explained(self):
        with open(os.path.join(ROOT, 'pr-watch', 'github_poll.py')) as fh:
            events = set(re.findall(r"ev\('([a-z_]+)'", fh.read()))
        for name in events:
            self.assertIn(name, self.text['conductor.md'])

    def test_requests_and_answers_match_between_the_agents(self):
        for word, other in (('TASK <TASK>', 'developer.md'), ('FIX <TASK>', 'developer.md'), ('OPEN_PR story=', 'developer.md'),
                            ('REFRESH_DOCS pr=', 'developer.md'), ('DOCS_REFRESHED pr=', 'developer.md'),
                            ('PR_OPENED pr=', 'developer.md'), ('REVIEW1 <TASK>', 'task-reviewer.md'),
                            ('FILTER <TASK>', 'task-reviewer.md'),
                            ('REVIEW2 <TASK>', 'codex-reviewer.md'), ('VERIFY pr=', 'codex-reviewer.md')):
            self.assertIn(word, self.text['conductor.md'])
            self.assertIn(word, self.text[other])
        self.assertNotIn('FIX_PR', ''.join(self.text.values()))

    def test_the_team_shares_one_scale_and_the_same_words(self):
        scale = [re.search(r'## Blocker or nit\n(.*?)\n## ', self.text[n], re.S).group(1)
                 for n in ('task-reviewer.md', 'codex-reviewer.md')]
        self.assertEqual(scale[0], scale[1])
        for word in ('from=review1\\|filter', '`MAP <question>`'):
            self.assertIn(word, self.text['conductor.md'])
            self.assertIn(word.replace('\\', ''), self.text['developer.md'])
        for phrase in ('`review 1: open`', 'ADVICE What breaks this design?'):
            self.assertIn(phrase, self.text['conductor.md'])
            self.assertIn(phrase, self.text['codex-reviewer.md'])
        for name in self.text:
            self.assertIn('**Your question:**', self.text[name])


if __name__ == '__main__':
    unittest.main()
