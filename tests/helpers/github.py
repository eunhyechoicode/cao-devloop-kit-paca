"""Stands in for GitHub: gives the branches and the pull requests of a list, and keeps what it was asked for."""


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
