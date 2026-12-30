import unittest

from shared.story.task_records_folders import story_folder_name


class TaskRecordsFoldersTest(unittest.TestCase):
    def test_story_folder_name_falls_back_to_summary(self):
        self.assertEqual(story_folder_name({'story': 'K-9', 'branch': 'feature/x', 'summary': 'Hello, World!'}),
                         'K-9-hello-world')


if __name__ == '__main__':
    unittest.main()
