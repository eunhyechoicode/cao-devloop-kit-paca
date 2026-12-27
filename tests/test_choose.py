"""paca-receiver/choose.py: which Story goes to the conductor, and why the others do not. Paca is the stand-in of
tests/test_paca_api.py, and GitHub gives two canned answers."""
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'paca-receiver'))
sys.path.insert(0, os.path.join(ROOT, 'bin'))
from choose import choose_next_story  # noqa: E402
from shared.github.api import GitHubError  # noqa: E402
from shared.story.records import Claims  # noqa: E402
from test_paca_api import CONDUCTOR, DANA, HELPER, STATUS, PacaCase, task, uid  # noqa: E402


class GitHub:
    def __init__(self):
        self.branches, self.pulls, self.asked, self.down = [], [], [], None

    def get(self, path, paginate=False):
        self.asked.append(path)
        if self.down:
            raise self.down
        if path.startswith('git/matching-refs/heads/'):
            return self.branches and [{'ref': f'refs/heads/{b}'} for b in self.branches
                                      if b.startswith(path[len('git/matching-refs/heads/'):])]
        rows = [{'number': n, 'head': {'ref': ref}} for n, ref in self.pulls]
        return rows if paginate else rows[:100]


class BoardCase(PacaCase):
    """A board with one Story that may start, DEV-8; the tests of the hand-over use it too."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(ROOT, 'workplace.json')) as fh:
            paca = json.load(fh)['paca']
        self.cfg = {'paca': dict(paca, **self.board('DEV', 8)), 'state_dir': os.path.join(self.dir, 'state')}
        self.gh = GitHub()

    def stories(self, *numbers, importance=0):
        """Waiting Stories that may start, instead of those on the board."""
        self.server.tasks = [task(n, 'Story', 'Todo', [CONDUCTOR], importance) for n in numbers]

    def blocks(self, *pairs):
        self.server.links = [(uid(100 + blocker), uid(100 + blocked), 'blocks') for blocker, blocked in pairs]

    def record(self, key, state, story_id=None):
        os.makedirs(os.path.join(self.cfg['state_dir'], 'stories'), exist_ok=True)
        with open(os.path.join(self.cfg['state_dir'], 'stories', key + '.json'), 'w') as fh:
            json.dump({'story': key, 'state': state, 'story_id': story_id}, fh)


class ChooseTest(BoardCase):
    def choose(self, chosen, **passed):
        """Checks which Story is chosen, and for each other one who acts and a part of the reason."""
        got = choose_next_story(self.cfg, self.paca, self.gh)
        self.assertEqual((got.story and got.story['key'], got.problem), (chosen, ''), got)
        self.assertEqual({p.key.replace('-', '_') for p in got.skipped_stories}, set(passed), got)
        for p in got.skipped_stories:
            person, words = passed[p.key.replace('-', '_')]
            self.assertEqual(p.needs_person, person == 'person', p)
            self.assertIn(words, p.reason)
        self.assertEqual(self.server.writes, [])

    def nothing(self, words):
        got = choose_next_story(self.cfg, self.paca, self.gh)
        self.assertEqual((got.story, got.skipped_stories), (None, []))
        self.assertIn(words, got.problem)

    def test_the_order_is_blockers_then_importance_then_number(self):
        for number, importance in ((23, 5), (21, 5), (22, 5), (24, 1), (20, 9), (19, 0)):
            self.server.tasks.append(task(number, 'Story', 'Backlog', [CONDUCTOR, HELPER], importance))
        self.server.tasks += [task(30, 'Bug', 'Review'), task(31, 'Task', 'Done')]
        self.blocks((30, 20), (31, 21))
        first = ('waits', 'DEV-21 comes first')
        self.choose('DEV-21', DEV_20=('waits', 'it is blocked by DEV-30, not Done yet'), DEV_22=first, DEV_23=first,
                    DEV_24=first, DEV_8=first, DEV_19=first)

    def test_only_what_the_start_rule_admits(self):
        self.server.tasks = [
            task(1, 'Story', 'Todo', [CONDUCTOR, DANA]), task(2, 'Story', 'Todo', [CONDUCTOR, uid(77)]),
            task(3, 'Bug', 'Todo', [CONDUCTOR]), task(4, 'Story', 'Refinement', [CONDUCTOR]),
            task(5, 'Story', 'In Progress', [CONDUCTOR]), task(6, 'Story', 'Todo', [HELPER]), task(7, 'Story', 'Todo')]
        self.choose(None, DEV_1=('person', 'it is assigned to a person: Dana Kim'), DEV_2=('person', 'no member any more'))
        self.assertEqual([path for path, _ in self.server.seen if path.endswith('/links')], [])   # nor asked for blockers
        self.server.tasks = []
        self.choose(None)

    def test_a_blocker_that_the_key_may_not_read_needs_a_person(self):
        self.blocks((899, 8))
        self.choose(None, DEV_8=('person', 'the key may not read it'))

    def test_nothing_starts_while_another_story_is_open(self):
        self.record('DEV-3', 'pr')
        self.choose(None, DEV_8=('waits', 'DEV-3 is open here'))
        self.assertEqual(self.gh.asked, [])
        self.record('DEV-3', 'merged')
        self.choose('DEV-8')

    def test_nothing_starts_while_one_was_handed_over_and_not_opened(self):
        self.stories(8, 9)
        for state in ('sending', 'delivered'):
            Claims(self.cfg).put('DEV-8', uid(108), state)
            held = ('waits', 'DEV-8 is open here or was handed over')
            self.choose(None, DEV_8=held, DEV_9=held)
        self.assertEqual([row['state'] for row in Claims(self.cfg).all()], ['delivered'])
        self.record('DEV-8', 'merged')   # it ran; the list was not brought up to it
        self.choose('DEV-9', DEV_8=('person', 'it already ran here as DEV-8'))

    def test_a_story_that_has_a_record(self):
        self.stories(8, 9)
        self.record('DEV-8', 'abandoned')
        self.choose('DEV-9', DEV_8=('person', 'it already ran here as DEV-8'))
        self.record('DEV-8', 'tasks', uid(108))   # just opened: the board does not show it yet
        self.choose(None, DEV_8=('waits', 'it is open here as DEV-8'), DEV_9=('waits', 'DEV-8 is open here'))

    def test_a_board_id_in_the_record_of_another_key(self):
        self.stories(8, 9)
        self.record('OLD-8', 'abandoned', uid(108))
        self.choose('DEV-9', DEV_8=('person', 'it already ran here as OLD-8'))

    def test_a_branch_or_a_pull_request(self):
        self.stories(8, 9, 10)
        self.gh.branches = ['story/DEV-8-login', 'story/DEV-100-other']
        self.gh.pulls = [(200 - n, f'story/OPS-{n}-x') for n in range(100)] + [
            (7, 'story/DEV-9-login'), (6, 'story/DEV-100-other')]
        self.choose('DEV-10', DEV_8=('person', 'the branch story/DEV-8-login'), DEV_9=('person', 'pull request #7'))
        self.gh.asked.clear()
        self.stories(11, 12)
        self.choose('DEV-11', DEV_12=('waits', 'DEV-11 comes first'))
        self.assertEqual(len(self.gh.asked), 2)   # only for the one that is chosen

    def test_a_circle_of_two(self):
        self.stories(7, 8, 9, 10)
        self.server.tasks.append(task(30, 'Bug', 'Todo'))
        self.blocks((30, 7), (8, 7), (7, 8), (7, 9))
        self.choose('DEV-10', DEV_7=('person', 'DEV-7 waits for DEV-8 waits for DEV-7'),
                    DEV_8=('person', 'DEV-8 waits for DEV-7 waits for DEV-8'), DEV_9=('waits', 'blocked by DEV-7'))

    def test_a_circle_of_three_also_while_another_story_is_open(self):
        self.stories(7, 8, 9)
        self.blocks((8, 7), (9, 8), (7, 9))
        self.record('DEV-3', 'tasks')
        self.choose(None, DEV_7=('person', 'DEV-7 waits for DEV-8 waits for DEV-9 waits for DEV-7'),
                    DEV_8=('person', 'form a circle'), DEV_9=('person', 'form a circle'))

    def test_a_circle_through_a_task_that_does_not_wait_itself(self):
        self.stories(7)
        self.server.tasks.append(task(30, 'Bug', 'Refinement'))
        self.blocks((30, 7), (7, 30))
        self.choose(None, DEV_7=('person', 'DEV-7 waits for DEV-30 waits for DEV-7'))
        self.server.tasks[1]['status_id'] = STATUS['Done']
        self.choose('DEV-7')

    def test_a_board_with_many_stories_costs_one_request_for_each(self):
        self.stories(*range(101, 121))
        self.choose('DEV-101', **{f'DEV_{n}': ('waits', 'DEV-101 comes first') for n in range(102, 121)})
        paths = [path for path, _ in self.server.seen]
        self.assertEqual((sum(p.endswith('/links') for p in paths), paths.count('')), (20, 2))

    def test_what_cannot_be_read_chooses_nothing(self):
        for self.gh.down in (GitHubError(503, 'down'), TimeoutError('timed out')):
            self.nothing('GitHub cannot be read: ')
        self.gh.down, self.gh.branches = None, None   # an answer without a body
        self.nothing('GitHub cannot be read: ValueError: no list of branches')
        self.gh.branches = []
        self.server.instead = (503, b'down')
        self.nothing('paca 503: down')
        self.server.instead = None
        self.choose('DEV-8')

    def test_settings_and_a_list_that_are_not_in_order_choose_nothing(self):
        self.cfg['paca']['statuses'] = dict(self.cfg['paca']['statuses'], done='')
        self.nothing('paca is unfinished, empty: statuses.done')
        self.cfg['paca']['statuses']['done'] = 'Done'
        right, self.cfg['paca']['members']['filter'] = self.cfg['paca']['members']['filter'], HELPER
        self.nothing('paca.members.filter has to be a service account')
        self.cfg['paca']['members']['filter'] = right
        os.makedirs(self.cfg['state_dir'], exist_ok=True)
        with open(Claims(self.cfg).path, 'w') as fh:
            fh.write('[{')
        self.nothing('state_corrupt')


if __name__ == '__main__':
    unittest.main()
