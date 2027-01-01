"""Which arguments are a permitted look, and which answers have the form of their subcommand."""
import unittest

from shared.agentsview.permitted_looks import PERMITTED_LOOKS, is_answer_of, is_permitted_look, permitted_forms


class PermittedLooksTest(unittest.TestCase):
    def test_the_looks_of_the_conductor_are_permitted(self):
        for arguments in (
                ['search', 'TASK K-1', '--since', '14d', '--in', 'messages', '--limit', '5', '--json'],
                ['search', '.', '--regex', '--failed', '--project', 'developer', '--since', '1d', '--json'],
                ['search', '--limit=5', 'the words --reveal and -x'],
                ['list', '--since', '1d', '--limit', '5', '--project', 'developer', '--json'], ['list'],
                ['get', 's1', '--json'],
                ['messages', 's1', '--around', '40', '--before', '2', '--after', '20', '--json']):
            with self.subTest(arguments):
                self.assertTrue(is_permitted_look(['session', *arguments]))

    def test_everything_else_is_refused(self):
        for arguments in (
                [], ['session'], ['--help'], ['--version'], ['sessions', 'get', 's1'], ['serve'], ['daemon', 'stop'],
                ['daemon', 'restart'], ['source', 'sync'], ['import', 'x'], ['prune'], ['update'], ['config', 'get'],
                *(['session', subcommand, 's1'] for subcommand in (
                    'delete', 'sync', 'export', 'watch', 'usage', 'label', 'parent', 'tool-calls', '--json', '')),
                ['--server', 'http://x', 'session', 'get', 's1'], ['session', '--local', 'get', 's1']):
            with self.subTest(arguments):
                self.assertFalse(is_permitted_look(arguments))

    def test_every_other_option_is_refused_for_each_subcommand(self):
        for subcommand, look in PERMITTED_LOOKS.items():
            for more in (['--reveal'], ['--reveal=true'], ['--server', 'http://x'], ['--server=http://x'], ['--pg'],
                         ['--server-token-file', 'x'], ['--machine', 'x'], ['--host', 'x'], ['--format', 'human'],
                         ['--local'], ['--json=false'], ['--sinc', '1d'], ['-r'], ['-'], ['--'], ['--', '--reveal'],
                         ['one word too many'], *([option] for option in look.options_with_value),
                         *([option, '--reveal'] for option in look.options_with_value)):
                with self.subTest(subcommand, more=more):
                    self.assertTrue(is_permitted_look(['session', subcommand, *look.words]))
                    self.assertFalse(is_permitted_look(['session', subcommand, *look.words, *more]))
        for arguments in (['search'], ['get'], ['messages', '--around', '4'], ['get', 's1', '--limit', '5'],
                          ['list', '--failed'], ['list', '--in', 'messages'], ['messages', 's1', '--since', '1d']):
            with self.subTest(arguments):
                self.assertFalse(is_permitted_look(['session', *arguments]))

    def test_the_permitted_forms_in_words(self):
        self.assertEqual(permitted_forms(), 'session search PATTERN with --since, --in, --limit, --project, --regex, '
                         '--failed, --json; session list with --since, --limit, --project, --json; session get ID with '
                         '--json; session messages ID with --around, --before, --after, --json')

    def test_only_the_json_form_of_the_subcommand_is_its_answer(self):
        answers = {'search': b'{"matches": []}', 'list': b'{"sessions": [{}], "total": 1}', 'get': b'{"id": "s1"}',
                   'messages': b'{"messages": [], "count": 0}'}
        for subcommand in PERMITTED_LOOKS:
            for form, answer in answers.items():
                with self.subTest(subcommand, form=form):
                    self.assertEqual(is_answer_of(subcommand, answer), form == subcommand)
            for answer in (b'', b'No sessions', b'\xff', b'[]', b'{}', b'null', b'[' * 100000, b'{"matches": null}',
                           b'{"sessions": {}}', b'{"id": 7}', b'{"messages": "x"}', answers[subcommand] + b'{}',
                           b'{"matches": [false]}', b'{"matches": [{}, NaN]}', b'{"sessions": [1]}',
                           b'{"messages": ["oops"]}', *(answers[subcommand][:-1] + b', "x": %b}' % constant
                                                        for constant in (b'NaN', b'Infinity', b'-Infinity'))):
                with self.subTest(subcommand, answer=answer[:60]):
                    self.assertFalse(is_answer_of(subcommand, answer))
