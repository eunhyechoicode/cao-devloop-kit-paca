"""Nothing is posted on GitHub, and nothing asked there, when one of the texts has a leak."""
import unittest

from shared.github.posts import (LeakFound, post_check_run, post_commit_status, post_issue_or_comment,
                                 post_pull_request_comment, post_pull_request_review)
from tests.helpers.github import GitHub

LEAK = 'x' * 65000 + ' /home/' + 'someone/notes'      # behind every place where a text is cut
SHA = 'a' * 40
# (function, its arguments without a text, its texts)
POSTS = (
    (post_commit_status, {'sha': SHA, 'state': 'success'},
     {'context': 'devloop/review', 'description': 'PASS', 'target_url': 'https://example.com/status'}),
    (post_check_run, {'sha': SHA, 'conclusion': 'success'},
     {'name': 'build-test', 'title': 'PASS', 'summary': 'All tests pass.', 'details_url': 'https://example.com/run'}),
    (post_pull_request_review, {'pr': 7, 'event': 'COMMENT', 'commit': SHA}, {'body': 'Looks right.'}),
    (post_pull_request_comment, {'pr': 8}, {'body': 'Was read.'}),
    (post_issue_or_comment, {}, {'title': 'devloop: stopped', 'body': 'Please look.'}),
)


class PostsTest(unittest.TestCase):
    def test_a_leak_in_any_text_is_refused_before_the_first_request(self):
        for post, others, texts in POSTS:
            for text_name in texts:
                with self.subTest(post.__name__, text=text_name):
                    github = GitHub()
                    with self.assertRaises(LeakFound) as refused:
                        post(github, **others, **{**texts, text_name: LEAK})
                    self.assertEqual((refused.exception.text_name, refused.exception.kinds), (text_name, ['home_path']))
                    self.assertEqual((github.asked, github.posted), ([], []))


if __name__ == '__main__':
    unittest.main()
