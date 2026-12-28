"""shared/old_pr_watch.py: a pr-watch from before it had its new name is found by the lock that it holds, however it was
started. The test holds the lock itself, as each old one did."""
import fcntl
import os
import tempfile
import unittest
from pathlib import Path

from shared.old_pr_watch import old_pr_watch


class OldPrWatchTest(unittest.TestCase):
    def test_it_is_found_while_it_runs_and_only_then(self):
        with tempfile.TemporaryDirectory(prefix='a kit ') as state:
            lock, cfg = Path(state, 'watch', 'watch.lock'), {'state_dir': state}
            self.assertEqual((old_pr_watch(cfg), os.listdir(state)), ('', []))      # no older kit was here
            lock.parent.mkdir()
            with open(lock, 'w') as held:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held.write('4711')
                held.flush()
                self.assertEqual(old_pr_watch(cfg), 'OLD_PROGRAM devloop-watch, the pr-watch from before the update, '
                                 f"still runs as process 4711, which `lsof '{lock}'` shows. Stop it with `kill "
                                 "4711`, or when it is this kit's unit with `systemctl --user disable --now "
                                 'devloop-watch`')
                held.truncate(0)        # as a second start of the old one did
                self.assertIn('as process <N>, which `lsof ', old_pr_watch(cfg))
                held.seek(0)
                held.write('4711')
                held.flush()
            self.assertEqual((old_pr_watch(cfg), lock.read_text()), ('', '4711'))


if __name__ == '__main__':
    unittest.main()
