"""The words of a Story's record were plain text before they were enums, and in the file they still are."""
import json
import os
import unittest

from tests.helpers.story import S, StoryCase, sha

# Written by the version before the enums: a task under way, one of a person for after the merge, and a stop.
OLD_RECORD = """{
  "story": "APPAI-456", "summary": "Login", "branch": "story/APPAI-456-login",
  "base_sha": "0000000000000000000000000000000000000001", "state": "tasks",
  "tasks": [
    {"key": "APPAI-458", "summary": "Page", "type": "Task", "source": "agent", "status": "implementing", "owner": "ai",
     "after_merge": false, "lane": "hard", "base": null, "head": null, "rounds": 0, "reviews": {}},
    {"key": "APPAI-459", "summary": "Try it", "type": "Task", "source": "agent", "status": "todo", "owner": "human",
     "after_merge": true, "lane": null, "base": null, "head": null, "rounds": 0, "reviews": {}}],
  "pr": null, "pr_rounds": 0, "final_rounds": 0, "pr_results": [], "created_at": "2026-12-27T19:53:36Z", "why": "",
  "criteria": [], "board_status": "in_progress", "sync_due": true, "planned": true, "story_id": null,
  "board": {"seen": {}},
  "history": [
    {"at": "2026-12-27T19:53:36Z", "event": "task", "task": "APPAI-458", "status": "implementing", "head": null,
     "owner": "ai"},
    {"at": "2026-12-27T19:53:36Z", "event": "block", "reason": "DEPENDENCY", "note": "waits for a library"}],
  "updated_at": "2026-12-27T19:53:36Z",
  "blocked": {"reason": "DEPENDENCY", "note": "waits for a library", "at": "2026-12-27T19:53:36Z",
              "resume": "in_progress", "step": "APPAI-458:implementing", "task": "APPAI-458", "head": null, "pr": null}
}"""


class StatusTest(StoryCase):
    def setUp(self):
        super().setUp()
        self.cfg['paca']['enabled'] = False
        self.path = os.path.join(self.cfg['state_dir'], 'stories', S + '.json')
        os.makedirs(os.path.dirname(self.path))
        self.write(OLD_RECORD)

    def write(self, text):
        with open(self.path, 'w') as fh:
            fh.write(text)

    def text(self):
        with open(self.path) as fh:
            return fh.read()

    def test_a_task_of_an_older_record_goes_on(self):
        self.st('resume', '--note', 'it is there')
        self.assertEqual(self.next(), 'NEXT APPAI-458 status=implementing rounds=0 lane=hard to=devloop-developer-hard '
                                      'summary=Page')
        to_review = self.st('task', '--task', 'APPAI-458', '--status', 'review', '--base', sha(10), '--head', sha(11))
        self.assertEqual(to_review, 'TASK APPAI-458 status=review rounds=0 to=devloop-reviewer-hard\n')
        self.assertEqual(self.st('human'), 'HUMAN APPAI-459 after-merge status=todo summary=Try it\n')
        self.assertIn('"status": "review"', self.text())

    def test_the_state_of_an_older_record_goes_on(self):
        line = 'APPAI-456 state={} tasks=0/2 pr={} branch=story/APPAI-456-login{}\n'
        self.assertEqual(self.run_cli('list'), line.format('tasks', None, ' blocked=DEPENDENCY'))
        self.st('pr', '--number', '7', '--head', sha(11))
        self.assertEqual(self.run_cli('list'), line.format('pr', 7, ' blocked=DEPENDENCY'))
        self.assertIn('"state": "pr"', self.text())
        self.assertEqual(self.st('close', '--result', 'abandoned'), 'CLOSED APPAI-456 abandoned\n')
        self.assertEqual((self.next(), self.run_cli('list')), ('CLOSED abandoned', line.format('abandoned', 7, '')))
        self.assertIn('"state": "abandoned"', self.text())

    def test_the_stop_of_an_older_record_goes_on(self):
        self.assertEqual(self.next(), 'BLOCKED reason=DEPENDENCY resume=in_progress step=APPAI-458:implementing '
                                      'note=waits for a library')
        self.assertEqual(self.st('resume', '--note', 'it is there'),
                         'RESUMED APPAI-456 reason=DEPENDENCY step=APPAI-458:implementing\n')
        self.assertEqual(self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'which one?'),
                         'BLOCKED APPAI-456 reason=HUMAN_DECISION\n')
        self.assertIn('"reason": "HUMAN_DECISION"', self.text())

    def test_the_reviews_the_results_and_the_end_of_an_older_record_go_on(self):
        old, given = json.loads(OLD_RECORD), {'base': sha(10), 'head': sha(11), 'report': 'r'}
        old['tasks'][0].update(status='filter', base=sha(10), head=sha(11),
                               reviews={'review': {'verdict': 'FAIL', **given}, 'filter': {'verdict': 'PASS', **given}})
        old.update(blocked=None, pr=7, pr_head=sha(11), state='pr',
                   pr_results=[{'stage': 'verify', 'verdict': 'PASS', **given}])
        self.write(json.dumps(old))
        self.assertEqual(self.next(), 'NEXT APPAI-458 status=filter rounds=0 lane=hard to=devloop-filter-hard '
                                      'review=FAIL filter=PASS summary=Page')
        self.st('task', '--task', 'APPAI-458', '--status', 'done')
        self.st('docs', '--head', sha(11))
        self.assertEqual(self.next(), f'FINAL_REVIEW pr=7 head={sha(11)}')
        self.st('pr-result', '--stage', 'final', '--verdict', 'FAIL', '--head', sha(11), '--report', 'r')
        self.assertEqual(self.next(), f'FIX_NEEDED from=final pr=7 head={sha(11)}')
        self.write(json.dumps({**old, 'state': 'abandoned', 'ended': {'how': 'deleted', 'found': 'it is gone'}}))
        self.assertEqual(self.next(), 'CLOSED abandoned deleted: it is gone')

    def test_a_status_that_is_none_is_named_with_the_allowed_ones(self):
        self.st('resume', '--note', 'it is there')
        unknown = self.text().replace('"status": "implementing"', '"status": "doing"')
        for command in (['next'], ['sync'], ['planned'], ['ack', '--note', 'seen'],
                        ['add-task', '--task', 'APPAI-460', '--summary', 'More']):
            self.write(unknown)
            self.assertEqual(self.st(*command, code=1), "UNKNOWN_STATUS APPAI-458 has the status 'doing'; allowed: "
                                                        'todo, implementing, review, filter, fixing, done', command)
        self.st('task', '--task', 'APPAI-458', '--status', 'implementing')      # this puts it right
        self.assertIn('NEXT APPAI-458 status=implementing', self.next())


if __name__ == '__main__':
    unittest.main()
