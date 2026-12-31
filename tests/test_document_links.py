"""The links of the kit's documents lead to files and headings that are there, and the settings and paths that they name
in plain words exist. test_playbooks.py does the same for the commands."""
import re
import tomllib
import unittest

from shared.kit_folder import KIT_FOLDER as ROOT

DOCUMENTS = [path for files in ('README.md', 'AGENTS.md', 'docs/*.md', 'setup/paca_policies/README.md')
             for path in sorted(ROOT.glob(files))]
SETTINGS = tomllib.loads((ROOT / 'workplace.toml').read_text(encoding='utf-8'))
CODE_BLOCK = re.compile(r'^ *```.*?^ *```', re.M | re.S)
# `cao.session` or `cao.session = "devloop"`, but not `clones.sh`, which is a file. One with a blank such as
# `team.<role>.model` is not read, and neither is a path with one.
SETTING = re.compile(r'`(?!\S+\.(?:json|py|sh)`)([a-z_]+(?:\.[\w-]+)+)(?: = [^`]*)?`')
PATH = re.compile(r'`((?:agents|bin|commands|docs|services|setup|shared|tests)/[\w./-]*)(?: [^`]*)?`')
PATHS_OF_OTHER_PROJECTS = ['bin/automerge_gate.py',                         # super-agent
                           'services/agent-runner/data/llm_models.json']    # Paca


def links_in(text):
    targets = re.findall(r'\]\(([^)\s]+)\)', CODE_BLOCK.sub('', text))
    return [target for target in targets if not re.match(r'https?:|mailto:', target)]


def anchors_of(text):
    """The anchors that GitHub makes from the headings; of two equal ones the second gets -1."""
    headings = re.findall(r'^#+ +(.+?) *$', CODE_BLOCK.sub('', text), re.M)
    anchors = [re.sub(r'[^\w\- ]', '', heading.lower()).replace(' ', '-') for heading in headings]
    earlier = [anchors[:place].count(anchor) for place, anchor in enumerate(anchors)]
    return [f'{anchor}-{count}' if count else anchor for anchor, count in zip(anchors, earlier)]


def leads_somewhere(document, text, target):
    name, _, anchor = target.partition('#')
    file = document.parent / name if name else document
    if name and not file.exists():
        return False
    if not anchor:
        return True
    if file.suffix != '.md':
        return False        # only Markdown has headings
    return anchor in anchors_of(file.read_text(encoding='utf-8') if name else text)


def broken_links(document, text):
    return [target for target in links_in(text) if not leads_somewhere(document, text, target)]


def is_setting(name):
    value = SETTINGS
    for key in name.split('.'):
        if not isinstance(value, dict) or key not in value:
            return False
        value = value[key]
    return True


def missing_settings(text):
    """The names whose first part is a table of workplace.toml, and which it does not have."""
    names = SETTING.findall(CODE_BLOCK.sub('', text))
    return [name for name in names if isinstance(SETTINGS.get(name.split('.')[0]), dict) and not is_setting(name)]


def missing_paths(text):
    names = PATH.findall(CODE_BLOCK.sub('', text))
    return [name for name in names if name not in PATHS_OF_OTHER_PROJECTS and not (ROOT / name).exists()]


class DocumentLinksTest(unittest.TestCase):
    def find_in_documents(self, find_broken):
        return [(str(document.relative_to(ROOT)), name) for document in DOCUMENTS
                for name in find_broken(document, document.read_text(encoding='utf-8'))]

    def test_each_link_leads_to_a_file_and_a_heading(self):
        self.assertEqual(self.find_in_documents(broken_links), [])

    def test_each_setting_that_is_named_exists(self):
        self.assertEqual(self.find_in_documents(lambda _, text: missing_settings(text)), [])

    def test_each_path_that_is_named_exists(self):
        self.assertEqual(self.find_in_documents(lambda _, text: missing_paths(text)), [])

    def test_what_is_a_broken_link(self):
        text = ('# 차례\n## Steps, `a_b`: 1\n## Steps, `a_b`: 1\n```sh\n# no heading\n[x](in-code.md)\n```\n'
                '[a](#차례) [b](#steps-a_b-1) [c](#steps-a_b-1-1) [d](paca.md#set-up) [e](../commands/)\n'
                '[f](../LICENSE) [g](https://example.com/none.md) [h](#no-heading) [i](#차) [j](none.md)\n'
                '[k](paca.md#none) [l](../docs/no/) [m](../LICENSE#x) [n](../commands/#x)')
        self.assertEqual(broken_links(ROOT / 'docs' / 'example.md', text),
                         ['#no-heading', '#차', 'none.md', 'paca.md#none', '../docs/no/', '../LICENSE#x',
                          '../commands/#x'])

    def test_what_is_a_missing_name(self):
        text = ('`cao.session`, `cao.session = "x"`, `team.devloop-filter.model`, `clones.sh`, `team.<role>.none`, '
                '`other.none`, `cao.none`, `cao.none = 1`, `team.devloop-none.model`, `limits.pr_fix_rounds.none`')
        self.assertEqual(missing_settings(text),
                         ['cao.none', 'cao.none', 'team.devloop-none.model', 'limits.pr_fix_rounds.none'])
        text = ('`docs/paca.md`, `bin/devloop check`, `services/`, `agents/playbooks/*.md`, `state/none.json`, '
                '`docs/none.md`, `bin/none check`, `setup/none/`')
        self.assertEqual(missing_paths(text), ['docs/none.md', 'bin/none', 'setup/none/'])


if __name__ == '__main__':
    unittest.main()
