"""setup/clones.sh with ChunkHound switched on: the index is made in new and old clones, and no fault in it ends the
script. Stand-ins are ChunkHound and gh, whose clone is an empty repository."""
import os
import shutil
import subprocess
import unittest

from shared.chunkhound.index_clones import HAS_GAPS
from shared.kit_folder import KIT_FOLDER
from shared.team.roles import TeamRole
from tests.helpers.chunkhound import ChunkHoundCase

WITH_CHUNKHOUND = '''[agent_tools]
enabled = true
[agent_tools.chunkhound]
enabled = true
roles = ["developer", "reviewer"]
[clones]
developer = "{}"
reviewer = "{}"
'''


class ClonesTest(ChunkHoundCase):
    def setUp(self):
        self.path = os.environ['PATH']      # before the stand-in's own: the script needs python3, mkdir and dirname
        super().setUp()
        gh = self.program.with_name('gh')
        gh.write_text('#!/bin/sh\nexec git init --quiet "$4"\n')        # gh repo clone REPO FOLDER -- --quiet
        gh.chmod(0o755)
        shutil.copy(KIT_FOLDER / 'workplace.toml', self.folder)
        self.old, self.new = self.make_clone('old'), self.folder / 'new'
        (self.folder / 'workplace.local.toml').write_text(WITH_CHUNKHOUND.format(self.old, self.new))

    def run_script(self):
        """What it prints about the clones and their index."""
        done = subprocess.run([KIT_FOLDER / 'setup' / 'clones.sh'], capture_output=True, text=True, env={
            'DEVLOOP_KIT': str(self.folder), 'HOME': str(self.folder), 'DEVLOOP_GIT_EMAIL': 'x@example.com',
            'PATH': f'{self.program.parent}:{self.path}'})
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        return [line for line in done.stdout.splitlines() if not line.startswith('SKIP ')]

    def test_new_and_old_clones_get_their_index_and_a_fault_ends_nothing(self):
        kept = f'KEEP {TeamRole.DEVELOPER} {self.old}'
        self.assertEqual(self.run_script(), [kept, f'CLONED {TeamRole.REVIEWER} {self.new}', f'INDEXED {self.old}',
                                             f'INDEXED {self.new}'])
        self.other_chunkhound(status=1)
        self.assertEqual(self.run_script(), [kept, f'KEEP {TeamRole.REVIEWER} {self.new}', *(
            f'INDEX_HAS_GAPS {clone}: ChunkHound ended with exit status 1; {HAS_GAPS}'
            for clone in (self.old, self.new))])

    def test_a_clone_that_no_setting_names_is_made_where_it_follows_from_the_teams_name(self):
        (self.folder / 'workplace.local.toml').write_text(
            f'clones_folder = "{self.folder}"\n[team]\nname = "old"\n[clones]\nfilter = "{self.old}"\n')
        self.assertEqual(self.run_script(), [
            f'KEEP {role} {self.old}' if role == TeamRole.FILTER else f'CLONED {role} {self.folder}/old/{role}'
            for role in TeamRole])


if __name__ == '__main__':
    unittest.main()
