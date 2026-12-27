"""The version of Python that the kit runs on and is tested with stands in .tool-versions and nowhere else."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# A number behind the word Python names the version to use. `Python <number> does ...` does not: it tells what that
# version itself does.
NAMES_A_VERSION = re.compile(r'(?:python|파이썬)\W{0,6}(?:version|버전)?\W{0,6}\d+\.\d+(?![\d.]* does\b)', re.I)


def read(name):
    return (ROOT / name).read_text(encoding='utf-8')


class PythonVersionTest(unittest.TestCase):
    def test_tool_versions_has_one_line_with_the_whole_number(self):
        self.assertRegex(read('.tool-versions'), r'\Apython \d+\.\d+\.\d+\n\Z')

    def test_the_workflow_takes_the_version_from_that_file(self):
        workflow = read('.github/workflows/test.yml')
        self.assertRegex(workflow, r'(?m)^ +- uses: actions/setup-python@\S+\n +with:\n'
                                   r' +python-version-file: \.tool-versions$')
        self.assertNotIn('python-version:', workflow)

    def test_no_other_file_names_a_version(self):
        listed = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, capture_output=True, text=True,
                                check=True).stdout.split('\0')
        files = [name for name in listed if name and name != '.tool-versions' and (ROOT / name).exists()]
        self.assertEqual([(name, found[0]) for name in files for found in NAMES_A_VERSION.finditer(read(name))], [])

    def test_what_names_a_version(self):
        for text in ('needs Python {}+', 'python-version: "{}"', 'python{} -m unittest', '파이썬 버전 {}'):
            self.assertRegex(text.format('3.9'), NAMES_A_VERSION)
        self.assertNotRegex('as Python {} does'.format('3.13'), NAMES_A_VERSION)


if __name__ == '__main__':
    unittest.main()
