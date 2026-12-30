"""Stands in for GitHub: gives the branches and the pull requests of a list, and keeps what it was asked for and what
was posted."""


class GitHub:
    def __init__(self):
        self.branches, self.pulls, self.asked, self.down = [], [], [], None
        self.posted = []
        self.owner, self.name = 'o', 'r'

    @property
    def bot_login(self):        # the App asks GitHub for its name too
        self.asked.append('bot_login')
        return 'kit[bot]'

    def get(self, path, paginate=False):
        self.asked.append(path)
        if self.down:
            raise self.down
        if path.startswith('git/matching-refs/heads/'):
            return self.branches and [{'ref': f'refs/heads/{b}'} for b in self.branches
                                      if b.startswith(path[len('git/matching-refs/heads/'):])]
        rows = [{'number': n, 'head': {'ref': ref}} for n, ref in self.pulls]
        return rows if paginate else rows[:100]

    def post(self, path, body):
        self.posted.append((path, body))
        return {'number': 41, 'html_url': 'https://example.com/41'}
