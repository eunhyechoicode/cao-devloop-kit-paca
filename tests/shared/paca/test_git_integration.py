"""shared/paca/git_integration.py against the local stand-in for Paca. No real server was asked, so these tests also hold
the assumptions 19 and 20 of shared/paca/api.py."""
import unittest

from shared.paca.git_integration import link_pull_request, linked_repository_id
from tests.helpers.paca import PacaCase, uid

LINKED, OTHER_HOST = uid(71), uid(72)


def repository(repository_id, full_path, host='github.com'):
    return {'id': repository_id, 'host': host, 'full_path': full_path}


class GitIntegrationTest(PacaCase):
    def test_the_id_of_the_linked_repository(self):
        self.server.lists['/git/repositories'] = [
            repository(uid(73), 'acme/other'), repository(OTHER_HOST, 'acme/web', host='gitlab.example.org'),
            repository(uid(74), 'acme/web-old'), repository(LINKED, 'Acme/Web')]
        for repo in ('Acme/Web', 'acme/web'):
            self.assertEqual(linked_repository_id(self.paca, repo), LINKED)

    def test_none_is_linked_and_paca_refuses_the_question(self):
        self.assertIsNone(linked_repository_id(self.paca, 'acme/web'))
        self.server.lists['/git/repositories'] = [repository(OTHER_HOST, 'acme/web', host='gitlab.example.org')]
        self.assertIsNone(linked_repository_id(self.paca, 'acme/web'))
        self.server.instead = (403, {'success': False, 'error_code': 'FORBIDDEN', 'error': 'insufficient permissions'})
        self.assertEqual(self.fails(linked_repository_id, self.paca, 'acme/web').status, 403)

    def test_a_pull_request_is_linked_to_a_task_by_its_key_or_its_id_also_twice(self):
        for ref in ('DEV-8', uid(108)):
            link_pull_request(self.paca, ref, LINKED, 57)
        self.assertEqual(self.sent(), [('POST', f'/tasks/{uid(108)}/git/change-requests',
                                        {'repository_id': LINKED, 'number': '57'}, None)] * 2)
        self.assertEqual(self.server.linked_pull_requests, {(uid(108), LINKED, '57')})

    def test_an_answer_of_another_form_than_the_call_expects(self):
        self.server.instead = (200, {'success': True, 'data': {'items': []}})
        self.assertEqual(self.fails(linked_repository_id, self.paca, 'acme/web').status, 0)
        self.server.instead = None
        self.answer_writes_with(200, {'success': True, 'data': {}})
        self.assertEqual(self.fails(link_pull_request, self.paca, uid(108), LINKED, 57).outcome, 'unknown')
        self.server.instead = None
        self.answer_writes_with(204, b'')
        self.assertEqual(self.fails(self.paca.add_comment, uid(108), 'Hello').outcome, 'unknown')


if __name__ == '__main__':
    unittest.main()
