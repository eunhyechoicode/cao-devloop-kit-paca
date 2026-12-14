"""leak_check, workplace rendering, and the story state machine (run through its CLI)."""
import json
import os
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

    def test_jira_can_be_disabled(self):
        with open(os.path.join(self.kit, 'workplace.local.json'), 'w') as fh:
            json.dump({'jira': {'enabled': False}}, fh)
        cfg = workplace.load(self.kit)
        text = workplace.render(cfg, os.path.join(self.kit, 'agents', 'devloop_conductor.md.tmpl'), 'conductor')
        self.assertNotIn('atlassian', text)


class StoryTest(unittest.TestCase):
    def setUp(self):
        self.kit = tempfile.mkdtemp()
        shutil.copy(os.path.join(ROOT, 'workplace.json'), self.kit)
        self.env = dict(os.environ, DEVLOOP_KIT=self.kit)

    def tearDown(self):
        shutil.rmtree(self.kit)

    def story(self, *args, ok=True):
        res = subprocess.run([sys.executable, os.path.join(ROOT, 'bin', 'story.py'), *args],
                             capture_output=True, text=True, env=self.env)
        if ok is not None:
            self.assertEqual(res.returncode == 0, ok, res.stdout + res.stderr)
        return res

    def test_task_needs_both_reviews_on_its_head(self):
        self.story('open', '--story', 'K-1', '--summary', 's', '--branch', 'story/k-1', '--base-sha', SHA1)
        self.story('add-task', '--story', 'K-1', '--task', 'K-2', '--summary', 't')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'review1', '--base', SHA1, '--head', SHA2)
        self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'review1', '--verdict', 'PASS',
                   '--head', SHA2, '--report', 'r1')
        refused = self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done', ok=False)
        self.assertIn('review2 not PASS', refused.stderr)
        stale = self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'review2', '--verdict', 'PASS',
                           '--head', SHA1, '--report', 'r2', ok=False)
        self.assertIn('STALE', stale.stderr)
        self.story('review', '--story', 'K-1', '--task', 'K-2', '--stage', 'review2', '--verdict', 'PASS',
                   '--head', SHA2, '--report', 'r2')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done')
        self.assertEqual(self.story('next', '--story', 'K-1').stdout.strip(), 'ALL_DONE')

    def test_a_fix_after_review_needs_new_reviews(self):
        self.story('open', '--story', 'K-1', '--summary', 's', '--branch', 'b', '--base-sha', SHA1)
        self.story('add-task', '--story', 'K-1', '--task', 'K-2', '--summary', 't')
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'review1', '--head', SHA1)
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
        self.assertEqual(self.story('next', '--story', 'K-1').stdout.split()[:2], ['WAIT_HUMAN', 'K-2'])
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'implementing', ok=False)
        self.story('task', '--story', 'K-1', '--task', 'K-2', '--status', 'done')
        self.assertEqual(self.story('next', '--story', 'K-1').stdout.split()[:2], ['NEXT', 'K-3'])
        self.story('task', '--story', 'K-1', '--task', 'K-3', '--status', 'review1', '--head', SHA1)
        for stage in ('review1', 'review2'):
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
