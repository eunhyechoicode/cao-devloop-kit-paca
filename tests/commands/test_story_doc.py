import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from commands.task_records.pages import PLACEHOLDER, START, index_page, sentence, story_page, task_page
from commands.task_records.review_reports import findings, read_reports
from commands.task_records.save_and_check import do_check, do_write
from shared.paca.links import for_github
from shared.story.records import read_record, write_record
from tests.helpers.old_kit import WITH_DEVLOOP, WITH_UNDERSCORE, record_with_old_names

B, H1, H2, H3 = '0' * 40, '1' * 40, '2' * 40, '3' * 40


def cfg_for(state_dir):
    return {
        'state_dir': state_dir, 'repo': 'owner/repo',
        'doc_tasks': {'enabled': True, 'dir': 'doc-tasks'},
        'team': {'name': 'devloop', 'conductor': {'label': 'Conductor M'},
                 'developer': {'label': 'Dev M', 'effort': 'medium'},
                 'developer-hard': {'label': 'Dev M', 'effort': 'xhigh'},
                 'reviewer': {'label': 'Rev M', 'effort': 'medium'},
                 'reviewer-hard': {'label': 'Rev M', 'effort': 'high'},
                 'filter': {'label': 'Small M', 'effort': 'low'},
                 'filter-hard': {'label': 'Dev M', 'effort': 'medium'}},
    }


def story():
    def rv(task, stage, verdict, head):
        return {'event': 'review', 'task': task, 'stage': stage, 'verdict': verdict, 'head': head}
    return {
        'story': 'K-1', 'summary': 'Points summary', 'branch': 'story/K-1-points-summary',
        'base_sha': B, 'created_at': '2026-12-14T00:00:00Z', 'why': 'Players see their totals.',
        'criteria': ['summary() returns the totals', 'tests pass'], 'pr': None, 'pr_results': [],
        'tasks': [
            {'key': 'K-2', 'summary': 'add summary()', 'status': 'done', 'lane': 'hard', 'base': B, 'head': H2,
             'rounds': 1, 'reviews': {'review': {'verdict': 'PASS', 'head': H2, 'by': 'reviewer-hard'},
                                      'filter': {'verdict': 'PASS', 'head': H2, 'by': 'filter-hard'}}},
            {'key': 'K-3', 'summary': 'docs', 'status': 'done', 'lane': 'normal', 'base': H2, 'head': H3, 'rounds': 0,
             'reviews': {'review': {'verdict': 'PASS', 'head': H3, 'by': 'reviewer'},
                         'filter': {'verdict': 'PASS', 'head': H3, 'by': 'filter'}}},
        ],
        'history': [rv('K-2', 'review', 'FAIL', H1), rv('K-2', 'filter', 'FAIL', H1),
                    rv('K-2', 'review', 'PASS', H2), rv('K-2', 'filter', 'PASS', H2),
                    rv('K-3', 'review', 'PASS', H3), rv('K-3', 'filter', 'PASS', H3)],
    }


def report(state_dir, name, text):
    folder = os.path.join(state_dir, 'reports', 'K-1')
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name), 'w') as fh:
        fh.write(text)


def quiet(fn, *args):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = fn(*args)
    return code, out.getvalue()


class StoryDocTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, 'state')
        self.repo = os.path.join(self.tmp.name, 'repo')
        os.makedirs(os.path.join(self.repo, '.git'))
        self.cfg = cfg_for(self.state)
        report(self.state, f'K-2-review-{H1[:8]}-20261214T000100Z.md',
               '# Review: K-2 — FAIL\nTotals can overflow.\n\n## Findings\n'
               '- [blocker] src/a.js:3 — Unchecked addition rounds totals. — Check each total.\n'
               '- [blocker] src/a.js:9 — A name could be clearer. — Rename it.\n')
        report(self.state, f'K-2-filter-{H1[:8]}-20261214T000200Z.md',
               '# Filter: K-2 — FAIL\nKept 1, dropped 1.\n\n## Findings\n'
               '- [blocker] src/a.js:3 — Unchecked addition rounds totals. — Check each total.\n\n## Dropped\n'
               '- [dropped] src/a.js:9 — the name — wording, not a blocker\n')
        report(self.state, f'K-2-review-{H2[:8]}-20261214T000300Z.md',
               '# Review: K-2 — PASS\nFixed.\n\n## Checks\n```sh\n# not a heading\nnpm test\n```\n')

    def tearDown(self):
        self.tmp.cleanup()

    def folder(self):
        return os.path.join(self.repo, 'doc-tasks', 'K-1-points-summary')

    def read(self, *parts):
        with open(os.path.join(*parts)) as fh:
            return fh.read()

    def test_why_reads_as_a_sentence(self):
        self.assertEqual(sentence('Why: one spend can empty a wallet.'), 'One spend can empty a wallet.')
        self.assertEqual(sentence('one spend can empty a wallet.'), 'One spend can empty a wallet.')
        self.assertEqual(sentence(None), '')

    def test_write_builds_story_task_pages_and_index(self):
        code, out = quiet(do_write, self.cfg, story(), 4, self.repo)
        self.assertEqual(code, 0)
        self.assertIn('TODO what-changed: K-2, K-3', out)
        page = self.read(self.folder(), 'README.md')
        self.assertIn('# K-1 · Points summary', page)
        self.assertIn('[#4](https://github.com/owner/repo/pull/4)', page)
        self.assertIn('- summary() returns the totals', page)
        self.assertEqual(page.count('Unchecked addition rounds totals.'), 1)   # the filter's list, not the review's too
        self.assertIn('| Filter on `1111111` | blocker | src/a.js:3 — Unchecked addition rounds totals. | '
                      'fixed; the reviews passed on `2222222` |', page)
        self.assertNotIn('A name could be clearer', page)   # the filter dropped it: its report says why
        self.assertNotIn('Check each total', page)  # the suggested fix stays on the task page
        self.assertIn('| [K-2](K-2.md) | Task | add summary() | AI, hard lane | [`2222222`]', page)
        task = self.read(self.folder(), 'K-2.md')
        self.assertIn('# K-2 · add summary()\n\nStory: [K-1](README.md)\n', task)
        self.assertIn('| Lane | hard |', task)
        self.assertIn('| Developer | Dev M xhigh |', task)
        self.assertIn('| Review | Rev M high |', task)
        self.assertIn('| Filter | Dev M medium |', task)
        self.assertIn('| 1 | [`1111111`]', task)
        self.assertIn('### Round 1 · Review: K-2 — FAIL', task)
        self.assertIn('### Round 1 · Filter: K-2 — FAIL', task)
        self.assertIn('#### Findings', task)
        self.assertIn('# not a heading', task)  # code fences are left alone
        index = self.read(self.repo, 'doc-tasks', 'README.md')
        self.assertIn('| [K-1](K-1-points-summary/README.md) | Points summary | 2 | [#4]', index)

    def test_a_page_is_made_without_reading_or_writing_a_file(self):
        st = story()
        reports = read_reports(self.cfg, st)
        no_file = AssertionError('a page maker reached for a file')
        with mock.patch('builtins.open', side_effect=no_file), mock.patch('os.open', side_effect=no_file), \
                mock.patch('os.listdir', side_effect=no_file):
            task = task_page(self.cfg, st, st['tasks'][0], '', reports)
            persons_task = task_page(self.cfg, st, {'key': 'K-4', 'owner': 'human'}, '', reports)
            page = story_page(self.cfg, st, 4, reports)
            index = index_page(self.cfg, [('K-1-points-summary', page)])
        self.assertIn('Totals can overflow.', task)
        self.assertIn('| Done by | a person |', persons_task)
        self.assertIn('Unchecked addition rounds totals.', page)
        self.assertIn('| [K-1](K-1-points-summary/README.md) | Points summary | 2 | [#4]', index)

    def test_a_record_of_an_older_kit_names_the_same_models(self):
        quiet(do_write, self.cfg, story(), 4, self.repo)
        page = self.read(self.folder(), 'K-2.md')
        for names in (WITH_DEVLOOP, WITH_UNDERSCORE):
            write_record(self.cfg, json.loads(record_with_old_names(json.dumps(story()), names)))
            quiet(do_write, self.cfg, read_record(self.cfg, 'K-1'), 4, self.repo)
            self.assertEqual(self.read(self.folder(), 'K-2.md'), page)

    def test_links_to_the_board_only_with_the_switch_on(self):
        st = story()
        st['tasks'].append({'key': 'K-4', 'summary': 'confirm on a phone', 'status': 'todo', 'owner': 'human'})
        self.cfg['paca'] = {'enabled': True, 'url': 'https://api.example.org', 'web_url': 'https://board.example.org'}

        def pages(**switch):
            self.cfg['doc_tasks'] = dict({'enabled': True, 'dir': 'doc-tasks'}, **switch)
            self.assertEqual(quiet(do_write, self.cfg, st, 4, self.repo)[0], 0)
            return [self.read(self.folder(), name) for name in ('README.md', 'K-2.md', 'K-4.md')] + [
                self.read(self.repo, 'doc-tasks', 'README.md')]
        on = pages(board_links=True)
        self.assertIn('| In Paca | [K-1](https://board.example.org/K-1) |', on[0])
        for page, key in zip(on[1:3], ('K-2', 'K-4')):
            self.assertIn(f'\nStory: [K-1](README.md) · In Paca: [{key}](https://board.example.org/{key})\n', page)
        for switch in ({}, {'board_links': False}, {'board_links': 'false'}):
            for page in pages(**switch):
                self.assertNotIn('example.org', page)
                self.assertNotIn('In Paca', page)
        # An address in a text from the board goes too, and does not stop the page.
        st['tasks'][2]['summary'] = 'Check https://board.example.org/K-5 and HTTPS://api.example.org/web/K-6'
        self.cfg['paca']['web_url'] = 'https://Board.example.org/'
        self.assertIn('https://board.example.org/K-5', pages(board_links=True)[2])
        off = pages()
        self.assertIn('| Check (board)/K-5 and (board)/web/K-6 |', off[0])
        self.assertIn('# K-4 · Check (board)/K-5 and (board)/web/K-6\n', off[2])
        self.cfg['paca']['web_url'] = 'https://api.example.org/web'       # begins with the other one
        self.assertIn('https://board.example.org/K-5 and (board)/K-6', pages()[2])
        for path, written in (('a)b', 'a%29b'), ('a(b)c', 'a%28b%29c')):
            self.cfg['paca']['web_url'] = f'https://board.example.org/{path}'
            self.assertIn(f'[K-1](https://board.example.org/{written}/K-1) |', pages(board_links=True)[0])
        # Another address that only begins like the board's stays.
        self.cfg['paca'].update(url='https://git', web_url='https://board.example.org/app')
        st['tasks'][2]['summary'] = ('See https://board.example.org/application, https://board.example.org/app.old, '
                                     'https://git.example.org, https://git-b and https://board.example.org/app. (https://git)\uc5d0\uc11c https://git\uc5d0\uc11c')
        off = pages()
        self.assertIn('See https://board.example.org/application, https://board.example.org/app.old, '
                      'https://git.example.org, https://git-b and (board). ((board))\uc5d0\uc11c (board)\uc5d0\uc11c', off[2])
        self.assertIn('[#4](https://github.com/owner/repo/pull/4)', off[0])
        for end, written in (('_', '(board)_'), *((x, f'https://board.example.org/app{x}') for x in ('_v2', '__old', '-old'))):
            self.assertEqual(for_github(self.cfg, f'https://board.example.org/app{end}'), written)
        self.cfg['paca']['web_url'] = 'https://board.example.org'
        for text in ('_{}_', '__{}__', '_See {}._'):
            self.assertEqual(for_github(self.cfg, text.format('https://board.example.org')), text.format('(board)'))
        self.cfg['paca'].update(url='', web_url='')
        self.assertNotIn('In Paca', ''.join(pages(board_links=True)))

    def test_a_blocker_the_filter_did_not_keep(self):
        st = story()
        task = st['tasks'][1]
        task['reviews']['review']['verdict'] = 'FAIL'
        st['history'][-2] = {'event': 'review', 'task': 'K-3', 'stage': 'review', 'verdict': 'FAIL', 'head': H3}
        report(self.state, f'K-3-review-{H3[:8]}-20261214T000500Z.md',
               '# Review: K-3 — FAIL\nA heading level.\n\n## Findings\n'
               '- [blocker] docs/a.md:1 — The title uses level two. — Use level one.\n')
        report(self.state, f'K-3-filter-{H3[:8]}-20261214T000600Z.md',
               '# Filter: K-3 — PASS\nNothing kept.\n\n## Findings\n\n## Dropped\n'
               '- [dropped] docs/a.md:1 — wording, not a blocker under AGENTS.md\n')
        quiet(do_write, self.cfg, st, 4, self.repo)
        page = self.read(self.folder(), 'README.md')
        self.assertIn('| [K-3](K-3.md) | Task | docs | AI, normal lane | [`3333333`]', page)
        self.assertIn('| 0 | FAIL | PASS |', page)
        self.assertIn('The title uses level two. | not kept by the filter; its report says why |', page)
        self.assertNotIn('wording, not a blocker', page)   # a dropped line is not a finding of its own
        detail = self.read(self.folder(), 'K-3.md')
        self.assertIn('done, the reviews passed on `3333333`', detail)
        self.assertIn('| 1 | [`3333333`](https://github.com/owner/repo/commit/3333333333333333333333333333333333333333) '
                      '| FAIL | PASS |', detail)
        self.assertIn('### Round 1 · Filter: K-3 — PASS', detail)

    def test_check_needs_what_changed_and_write_keeps_it(self):
        quiet(do_write, self.cfg, story(), 4, self.repo)
        code, out = quiet(do_check, self.cfg, story(), self.repo)
        self.assertEqual(code, 1)
        self.assertIn('MISSING what-changed K-2', out)
        for key in ('K-2', 'K-3'):
            path = os.path.join(self.folder(), f'{key}.md')
            text = self.read(path).replace(PLACEHOLDER, f'{key} added a thing.')
            with open(path, 'w') as fh:
                fh.write(text)
        quiet(do_write, self.cfg, story(), 4, self.repo)
        self.assertIn('K-2 added a thing.', self.read(self.folder(), 'K-2.md'))
        code, out = quiet(do_check, self.cfg, story(), self.repo)
        self.assertEqual((code, out.strip()), (0, 'OK doc-tasks/K-1-points-summary'))

    def test_check_names_what_a_stopped_write_left(self):
        st = dict(story(), branch='story/K-1.tmp',
                  tasks=[{'key': 'K-4', 'summary': 'confirm on a phone', 'status': 'todo', 'owner': 'human'}])
        quiet(do_write, self.cfg, st, 4, self.repo)
        self.assertEqual(quiet(do_check, self.cfg, st, self.repo), (0, 'OK doc-tasks/K-1.tmp\n'))
        os.mkdir(os.path.join(self.repo, 'doc-tasks/K-1.tmp/.old'))
        left = ('doc-tasks/K-1.tmp/.old/K-4.md.tmp', 'doc-tasks/K-1.tmp/K-4.md.tmp',
                'doc-tasks/README.md.0123.tmp')
        for path in left:
            open(os.path.join(self.repo, path), 'w').close()
        code, out = quiet(do_check, self.cfg, st, self.repo)
        self.assertEqual((code, sorted(out.splitlines())),
                         (1, [f'LEFT {path} by a write that was stopped: delete it' for path in left]))

    def test_a_leaking_report_is_not_written(self):
        report(self.state, f'K-3-review-{H3[:8]}-20261214T000400Z.md',
               '# Review: K-3 — PASS\nRan in /home/someone/work/repo.\n')
        code, out = quiet(do_write, self.cfg, story(), 4, self.repo)
        self.assertEqual(code, 2)
        self.assertIn('HIT home_path', out)
        self.assertFalse(os.path.exists(os.path.join(self.folder(), 'K-3.md')))

    def test_earlier_findings_of_a_re_review_are_not_new_findings(self):
        text = ('# Review: K-2 — PASS (re-review)\nok\n\n## Earlier findings\n- [blocker] totals — FIXED\n'
                '\n## Findings\n- [nit] a.js:1 — long line\n')
        self.assertEqual(findings(text), [('nit', 'a.js:1 — long line')])
        self.assertEqual(findings('- [major] no heading at all'), [('major', 'no heading at all')])

    def test_a_persons_task_gets_a_short_page_and_needs_no_what_changed(self):
        st = story()
        st['tasks'].append({'key': 'K-4', 'summary': 'confirm on a phone', 'status': 'todo',
                            'owner': 'human', 'after_merge': True, 'reviews': {}, 'rounds': 0})
        quiet(do_write, self.cfg, st, 4, self.repo)
        page = self.read(self.folder(), 'K-4.md')
        self.assertIn('| Done by | a person |', page)
        self.assertIn('| When | after the merge |', page)
        self.assertIn('Its outcome is recorded on the board.', page)
        self.assertNotIn(START, page)
        self.assertIn('| [K-4](K-4.md) | Task | confirm on a phone | person, after merge |', self.read(self.folder(), 'README.md'))
        code, out = quiet(do_check, self.cfg, st, self.repo)
        self.assertNotIn('K-4', out)

    def test_not_a_repository(self):
        with self.assertRaises(SystemExit):
            do_write(self.cfg, story(), 4, self.tmp.name)


if __name__ == '__main__':
    unittest.main()
