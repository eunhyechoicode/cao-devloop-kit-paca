"""Checks what Claude Code would do in the Analyst's folder: which hooks run there besides the kit's own, and whether
the limits of the folder's project settings hold. It only reads. Where the files stand, and which plugin is enabled, is
from Claude Code's documentation: settings, hooks, managed settings, and how plugins load."""
import json
import os
import sys
from pathlib import Path

from commands.analyst_folder.clone_mark import clone_in, open_mark
from commands.analyst_folder.project_settings import project_settings

MANAGED_FOLDERS = (Path('/etc/claude-code'), Path('/Library/Application Support/ClaudeCode'))      # Linux, macOS
# With one of the first two the kit's hook does not run, with the last one no deny of the project settings counts.
SWITCHES = ('disableAllHooks', 'allowManagedHooksOnly', 'allowManagedPermissionRulesOnly')
NO_MARKETPLACES = ('skills-dir', 'synced', 'inline', 'builtin')     # what else stands after the @ of a plugin


def check_folder(folder):
    clone = clone_in(folder)
    mark = open_mark(clone)
    if not mark:
        sys.exit(f'REFUSED `devloop analyst_clone make` did not make {clone.parent}')
    mark.close()
    check = FolderCheck(clone.parent)
    check.check_settings()
    check.check_plugins()
    findings = dict.fromkeys(' '.join(finding.split()) for finding in check.findings)
    for finding in findings:
        print(finding)
    print(f'FOUND {len(findings)}' if findings else "OK nothing found: no hook but the kit's own, and the limits hold")
    sys.exit(1 if findings else 0)


def settings_files(folder, users_folder):
    """Whose settings they are, and the file. What a later file says goes before what an earlier one says."""
    root = next((place for place in (folder, *folder.parents) if (place / '.git').exists()), folder)
    # In a repository the local settings stand at its root, but not when that is the home folder.
    local_folders = {folder: None} if root == Path.home().resolve() else {folder: None, root: None}
    managed = [file for place in MANAGED_FOLDERS for file in (
        place / 'managed-settings.json', *sorted(place.glob('managed-settings.d/[!.]*.json')))]
    return [('USER', users_folder / 'settings.json'), ('PROJECT', folder / '.claude' / 'settings.json'),
            *(('LOCAL', place / '.claude' / 'settings.local.json') for place in local_folders),
            *(('MANAGED', file) for file in managed)]


def part(found, name):
    """The object with this name. What has another form is of no use to Claude Code either."""
    return found[name] if isinstance(found.get(name), dict) else {}


class FolderCheck:
    def __init__(self, folder):
        self.folder, self.findings = folder, []
        self.users_folder = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
        self.enabled = {}       # plugin: true or false, as the settings say

    def read(self, where, file):
        """The JSON object in this file; an empty one when there is no file."""
        try:
            found = json.loads(file.read_bytes())
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            found = None
        if isinstance(found, dict):
            return found
        self.findings.append(f'{where} {file}: cannot be read as a JSON object, so nothing is known about it')
        return {}

    def find_hooks(self, where, file, hooks, owner=''):
        """A finding names the event and never the command, which could hold a key."""
        self.findings += [f'{where} {file}: a hook for {event}{owner}' for event, groups in hooks.items() if groups]

    def check_settings(self):
        for where, file in settings_files(self.folder, self.users_folder):
            settings = self.read(where, file)
            hooks = part(settings, 'hooks')
            if where == 'PROJECT':
                self.compare_with_the_kits(file, hooks, part(settings, 'permissions').get('deny') or [])
            self.find_hooks(where, file, hooks)
            self.findings += [f"{where} {file}: {switch} turns the kit's hook or its limits off"
                              for switch in SWITCHES if settings.get(switch)]
            self.enabled |= part(settings, 'enabledPlugins')

    def compare_with_the_kits(self, file, hooks, denied):
        """It takes the event of the kit's hook out of `hooks`: the others are left."""
        kits = project_settings(self.folder)
        for event, groups in kits['hooks'].items():
            if hooks.pop(event, None) != groups:
                self.findings.append(f"PROJECT {file}: for {event} there is not just the hook that `make` writes")
        missing = [rule for rule in kits['permissions']['deny'] if rule not in denied]
        if missing:
            self.findings.append(f"PROJECT {file}: does not deny {', '.join(missing)}")

    def check_plugins(self):
        records = self.users_folder / 'plugins'
        for origin, place, pattern in (('skills-dir', self.users_folder / 'skills', '*'),
                                       ('skills-dir', self.folder / '.claude' / 'skills', '*'),
                                       ('synced', records / 'synced', '**')):
            for file in sorted(place.glob(f'{pattern}/.claude-plugin/plugin.json')):
                manifest = self.read('PLUGIN', file)
                plugin = f"{manifest.get('name')}@{origin}"
                if self.enabled.get(plugin, manifest.get('defaultEnabled', True)):
                    self.check_plugin(plugin, file.parents[1])
        marketplaces = (self.read('PLUGIN', records / 'known_marketplaces.json')
                        | self.read('PLUGIN', records / 'known_marketplaces_claudeai.json'))
        installs = part(self.read('PLUGIN', records / 'installed_plugins.json'), 'plugins')
        for plugin, is_on in self.enabled.items():
            name, _, origin = plugin.rpartition('@')
            if is_on and origin not in NO_MARKETPLACES:
                folders = [Path(install['installPath']) for install in installs.get(plugin, [])]
                self.check_marketplace_plugin(plugin, name, part(marketplaces, origin), folders)

    def check_marketplace_plugin(self, plugin, name, marketplace, folders):
        if marketplace:
            root = Path(marketplace['installLocation'])
            file = root / '.claude-plugin' / 'marketplace.json'
            entry = next((one for one in self.read('PLUGIN', file).get('plugins', []) if one['name'] == name), {})
            self.find_hooks('PLUGIN', file, part(entry, 'hooks'), f' of {plugin}')
            # From a marketplace in a folder of this machine it runs where it stands there, not as the installed copy.
            if marketplace['source']['source'] == 'directory' and isinstance(entry.get('source'), str):
                folders = [root / entry['source']]
        folders = [folder for folder in folders if folder.is_dir()]
        if not folders:
            self.findings.append(f'PLUGIN {plugin} is enabled, but its files were not found: its hooks are not known')
        for folder in folders:
            self.check_plugin(plugin, folder)

    def check_plugin(self, plugin, folder):
        file, owner = folder / '.claude-plugin' / 'plugin.json', f' of {plugin}'
        declared = self.read('PLUGIN', file).get('hooks', [])
        declared = declared if isinstance(declared, list) else [declared]
        for hooks in [one for one in declared if isinstance(one, dict)]:
            self.find_hooks('PLUGIN', file, hooks, owner)
        for file in [folder / path for path in ('hooks/hooks.json', *declared) if isinstance(path, str)]:
            found = self.read('PLUGIN', file)
            self.find_hooks('PLUGIN', file, part(found, 'hooks'), owner)
            if found.get('modules'):    # hooks as functions of JavaScript, which name their events there
                self.findings.append(f'PLUGIN {file}: a module with hooks{owner}')
