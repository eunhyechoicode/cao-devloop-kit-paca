"""A Story that a person took over or deleted: what the commands of devloop story do when they find it so."""
import contextlib
import io
import unittest
from unittest import mock

from commands.gate.auto_merge import turn_off
from commands.gate.decision import decide
from shared.story.records import write_auto_merge
from tests.helpers.paca import DANA
from tests.helpers.story import LEE, OpenStoryCase, S, sha


class StoryLostTest(OpenStoryCase):
    def lost(self, how, found, *cmd):
        """The command that finds the Story lost says so, and after it nothing is done or written any more."""
        self.server.writes.clear()
        out = self.st(*cmd, code=12)
        self.assertIn(f'{how.upper()} {S} {found}', out)
        self.assertEqual((self.record()['state'], self.record()['blocked']), ('abandoned', None))
        self.assertEqual(self.record()['ended']['how'], how)
        self.assertTrue(all(session['end'] for session in self.record()['sessions']))
        for args in (('sync',), ('resume', '--note', 'n'), ('verify', '--head', sha(20)), ('close', '--result', 'abandoned')):
            self.assertIn(f'REFUSED {S} is closed (abandoned {how}: {found}', self.st(*args, code=1))
        self.st('ack', '--note', 'n')
        self.assertEqual(self.server.writes, [])

    def test_a_story_a_person_took_over_or_deleted_ends_where_it_is_read(self):
        def bug():
            self.add('APPAI-458', 'Bug')
            self.st('sync')

        def merged():
            self.merged = True
            self.st('merged')
            self.merged = False
            self.st('result', '--tests', 'all pass')
            self.st('reported', '--step', 'field')
            self.st('reported', '--step', 'comment')

        def unasked():
            self.failing('comment', (503, b'down'))
            self.ask()
            self.works()

        def giving_up():
            self.st('block', '--reason', 'HUMAN_DECISION', '--note', 'n')
            self.failing('comment', (503, b'down'))
            self.st('close', '--result', 'abandoned', code=9)
            self.works()
        resume = ('resume', '--note', 'n')
        for name, before, cmd in (
                ('sync', lambda: None, ('sync',)),
                ('a write to the Story', lambda: None, ('verify', '--head', sha(20))),
                ('a write to a subtask', bug, ('task', '--task', 'APPAI-458', '--status', 'implementing', '--lane', 'hard')),
                ('the last look', merged, ('close', '--result', 'merged')),
                ('a question waits', self.ask, resume), ('a comment came too', lambda: self.ask() and self.comment(LEE), resume),
                ('answered in chat', self.ask, (*resume, '--answered-in-chat')),
                ('the question is not out', unasked, ('ack', '--note', 'n')),
                ('while it is given up', giving_up, ('ack', '--note', 'n'))):
            for who, found in (((DANA,), f'it is assigned to Dana Kim ({DANA}), no longer to the conductor'),
                               ((), 'it is assigned to nobody'), (None, 'Paca has no such task any more')):
                with self.subTest(name, found=found):
                    self.setUp()
                    self.build()
                    before()
                    if who is None:
                        self.server.tasks.remove(self.item(S))
                    else:
                        self.give(S, *who)
                    self.lost('deleted' if who is None else 'taken_over', found, *cmd)

    def test_only_a_story_that_paca_does_not_know_is_deleted(self):
        self.build()
        before = self.record()
        for answer in ((404, b'{"error_code":"PROJECT_NOT_FOUND"}'), (403, b'forbidden'), (503, b'down')):
            self.server.instead = answer
            self.assertIn('PACA_UNREADABLE', self.st('sync', code=1))
            self.assertEqual(self.record(), before)
        self.works()
        self.add('APPAI-458', 'Bug')
        self.st('sync')
        self.server.tasks.remove(self.item('APPAI-458'))              # a subtask is a stop, as before
        out = self.st('task', '--task', 'APPAI-458', '--status', 'implementing', '--lane', 'hard', code=11)
        self.assertIn('BOARD_REFUSED APPAI-458', out)

    def test_auto_merge_goes_off_when_the_story_is_lost(self):
        for how, act in (('taken_over', lambda: self.give(S, DANA)),
                         ('deleted', lambda: self.server.tasks.remove(self.item(S)))):
            with self.subTest(how):
                self.setUp()
                self.build()
                self.to_gate()
                write_auto_merge(self.cfg, S, sha(20))
                act()
                self.assertIn(f'DISARM run KIT/bin/devloop merge_gate --story {S} --disarm now',
                              self.st('sync', code=12))
                self.assertIn(f'--disarm, then: CLOSED abandoned {how}', self.next())
                pull = {'number': 7, 'state': 'open', 'base': {'ref': self.cfg['base_branch']}, 'user': {'login': 'owner'},
                        'head': {'sha': sha(20)}, 'auto_merge': {'merge_method': 'squash'}}
                self.assertEqual(decide(self.cfg, self.record(), pull, [], [], [], [], {}, {}, {}, 'bot'),
                                 ('DENY', 'story_closed'))
                with mock.patch('commands.gate.auto_merge.gh_pr') as gh, contextlib.redirect_stdout(io.StringIO()):
                    self.assertTrue(turn_off(self.cfg, S, pull))
                self.assertIn('--disable-auto', gh.call_args.args)
                self.assertTrue(self.next().startswith(f'CLOSED abandoned {how}'))

    def test_a_take_over_counts_also_when_the_members_cannot_be_read(self):
        self.build()
        self.to_gate()
        write_auto_merge(self.cfg, S, sha(20))
        self.give(S, DANA)
        del self.server.lists['/members']
        out = self.st('sync', code=12)
        self.assertIn(f'TAKEN_OVER {S} it is assigned to {DANA}, no longer', out)
        self.assertIn('DISARM', out)


if __name__ == '__main__':
    unittest.main()
