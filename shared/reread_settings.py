"""The settings for a program that runs all the time, read again at each of its rounds: one look of devloop-pr-watch, or
one time that the receiver looks for work. A person changes workplace.local.toml, and the program goes on with the new
values; while the files are wrong, it goes on with the last good ones. Library only.

What it knows is only in memory: a program that starts takes the files as they are.
"""
import copy
import re
import time
from collections import namedtuple
from enum import StrEnum

from shared.alerts import notify_user
from shared.connections import LOST_ALERT_RETRY_SECONDS
from shared.settings import WrongSettingsFile, dotted, read_settings, toml_name
from shared.story.records import open_stories
from shared.team.roles import TeamRole


class EffectTime(StrEnum):
    """When a change of a setting takes effect in a program that runs all the time."""
    NEXT_ROUND = 'at the next round'
    NEXT_STORY = 'at the next Story'            # with no Story open that is the next round
    AFTER_RESTART = 'after a restart'


Effect = namedtuple('Effect', 'time to_restart', defaults=('',))
RECEIVER, PR_WATCH = 'devloop-paca-receiver', 'devloop-pr-watch'
TEAM = f'the team (first bin/devloop team install), {RECEIVER} and {PR_WATCH}'

# When a change takes effect, for a setting or for each setting of a table. What is not here takes effect at the next
# round; the two that are here with that time get a line in the log that names the open Story.
EFFECTS = {
    **dict.fromkeys(('merge_policy', 'limits'), Effect(EffectTime.NEXT_ROUND)),
    **dict.fromkeys(('repo', 'base_branch', 'checks', 'doc_tasks', 'paca.enabled', 'paca.url', 'paca.project_id',
                     'paca.task_prefix', 'paca.statuses', 'paca.types', 'paca.members', 'paca.accounts'),
                    Effect(EffectTime.NEXT_STORY)),
    **{f'paca_receiver.{name}': Effect(EffectTime.AFTER_RESTART, RECEIVER)
       for name in ('name', 'address', 'listen_on_every_interface', 'port', 'path', 'cert_file', 'key_file',
                    'secret_file', 'start_secret_file')},
    'watch.name': Effect(EffectTime.AFTER_RESTART, PR_WATCH),
    'paca.mcp': Effect(EffectTime.AFTER_RESTART, f'the agent {TeamRole.CONDUCTOR}, which starts the MCP server'),
    **{name: Effect(EffectTime.AFTER_RESTART, TEAM)
       for name in ('cao.session', 'cao.group', *(f'team.{role}.{name}' for role in TeamRole for name in (
           'profile', 'provider', 'model', 'effort', 'workdir')))},
}

# Tables for the next Story whose settings the check compares with each other: a change in one group waits as one. Each
# other setting waits alone.
COMPARED = (('paca.statuses',), ('paca.types',), ('paca.members', 'paca.accounts'))

# A change that waits: the values that it brings, and the Stories that were open when it was seen.
Wait = namedtuple('Wait', 'values stories')


def rows_with(time):
    """The names in EFFECTS with this time."""
    return [name for name, effect in EFFECTS.items() if effect.time == time]


def waits_as_one(name):
    """The names of all that waits together with this setting."""
    return next((names for names in COMPARED if name.startswith(names)), (name,))


def settings_named(lines):
    """The names of the settings with which these lines of the check begin. The rest of a line may repeat a value."""
    return list(dict.fromkeys(re.match(r'(?:"(?:\\.|[^"\\])*"|[^\s":])+', line)[0] for line in lines))


def changed_below(path, old, new):
    """The TOML names of the settings in the table at `path` that differ between these two of it, never a value."""
    if isinstance(old, dict) and isinstance(new, dict):
        return [name for key in {**old, **new} for name in changed_below([*path, key], old.get(key), new.get(key))]
    return [] if old == new else [toml_name(path)]


def changed_names(old, new, rows):
    """The same for these rows of two settings."""
    return [name for row in rows for name in changed_below(row.split('.'), dotted(old, row), dotted(new, row))]


def keep_value(settings, row, old):
    """Give this row of `settings` the value it has in `old`."""
    *tables, key = row.split('.')
    for table in tables:
        settings = settings.get(table)
        if not isinstance(settings, dict):      # the check says so
            return
    value = dotted(old, row)
    if value is None:
        settings.pop(key, None)
    else:
        settings[key] = copy.deepcopy(value)


class SettingsReader:
    """The settings of one program. `check` is that of its start: it takes settings and returns the lines that say what
    is wrong with them, each with the name of the setting first. `settings` are those of the start, from load()."""

    def __init__(self, settings, store, check):
        self.last_good, self.store, self.check = settings, store, check
        self.last_read = settings       # the last good reading, also with what waits
        self.waits = {}                 # {the names of what waits as one: Wait}
        self.what_is_wrong, self.user_knows, self.next_alert_at = '', False, 0

    def settings_for_this_round(self):
        """Read the files. Returns the new settings, or the last good ones as a whole when something is wrong. What it
        has returned is never changed afterwards."""
        try:
            read = read_settings(self.last_good['kit'])
        except WrongSettingsFile as exc:
            lines = str(exc).splitlines()
            old_names = settings_named(line[2:] for line in lines if line.startswith('- '))
            return self.stay_with_last_good(old_names, ' '.join(lines))
        stories = list(open_stories(self.last_good))
        without_story = copy.deepcopy(read)     # what this round would get with no Story open
        lines = self.hold_until_restart(without_story, read)
        settings = copy.deepcopy(without_story)
        waits = self.hold_until_next_story(settings, stories)
        if self.check(settings):
            errors = self.check(without_story) or self.hold_with_the_board(settings, waits)
            if errors:
                return self.stay_with_last_good(settings_named(errors))
        if self.what_is_wrong:
            self.store.log('the settings are good again')
        lines = self.lines_of_changes(settings, read, stories) + lines
        for line in lines + self.lines_of_new_waits(read, waits):
            self.store.log(line)
        self.last_good, self.last_read, self.waits = settings, read, waits
        self.what_is_wrong, self.user_knows, self.next_alert_at = '', False, 0
        return settings

    def stay_with_last_good(self, names, words=''):
        """What is wrong are the settings with these names, or else what `words` says. The log gets it once, the user
        one alert until the files are good again. One that no channel took is tried again, but not at each round."""
        what_is_wrong = f"{', '.join(names)}; `bin/devloop workplace check` says why" if names else words
        if what_is_wrong != self.what_is_wrong:
            self.store.log(f'the settings are wrong, the last good ones stay: {what_is_wrong}')
            self.what_is_wrong = what_is_wrong
        if not self.user_knows and time.monotonic() >= self.next_alert_at:
            self.next_alert_at = time.monotonic() + LOST_ALERT_RETRY_SECONDS
            self.user_knows = notify_user(
                self.last_good, self.store, '[devloop] the settings are wrong',
                f'workplace.toml or workplace.local.toml is wrong, so {self.store.name} goes on with the last good '
                f'settings. state/{self.store.name}/log.md says what is wrong.')
        return self.last_good

    def hold_until_restart(self, settings, read):
        """Returns the lines for the log about what this reading changed."""
        lines = []
        for row in rows_with(EffectTime.AFTER_RESTART):
            keep_value(settings, row, self.last_good)
            new = changed_names(self.last_read, read, [row])
            if names := [name for name in changed_names(self.last_good, read, [row]) if name in new]:
                lines.append(f"{', '.join(names)}: the change takes effect {EffectTime.AFTER_RESTART} of "
                             f'{EFFECTS[row].to_restart}')
        return lines

    def hold_until_next_story(self, settings, stories):
        """Returns {the names of what waits as one: Wait}."""
        waits = {}
        alone = [row for row in rows_with(EffectTime.NEXT_STORY) if not any(row in rows for rows in COMPARED)]
        for names in (*COMPARED, *((name,) for name in changed_names(self.last_good, settings, alone))):
            wait = Wait([dotted(settings, name) for name in names], stories)
            seen = self.waits.get(names)
            if seen and seen.values == wait.values:
                wait = seen
            if changed_names(self.last_good, settings, names) and set(wait.stories) & set(stories):
                waits[names] = wait
                for name in names:
                    keep_value(settings, name, self.last_good)
        return waits

    def hold_with_the_board(self, settings, waits):
        """For files that are good, but not while a part of them waits: paca.enabled decides what may stand in the
        tables of the board. What the check names waits too, for the same Stories; when that is not enough, so does
        paca.enabled itself. Returns what the check still says."""
        stories = [story for names, wait in waits.items() if names[0].startswith('paca.') for story in wait.stories]
        for needed in (settings_named(self.check(settings)), ['paca.enabled']):
            for names in map(waits_as_one, needed):
                if changed_names(self.last_good, settings, names):
                    waits[names] = Wait([dotted(settings, name) for name in names], list(dict.fromkeys(stories)))
                    for name in names:
                        keep_value(settings, name, self.last_good)
            errors = self.check(settings)
            if not errors:
                break
        return errors

    def lines_of_new_waits(self, read, waits):
        """The lines for the log about what did not wait before this reading, or waits with another value now."""
        return [f"{', '.join(changed_names(self.last_good, read, names))}: the change waits until "
                f"{', '.join(wait.stories)} is closed"
                for names, wait in waits.items() if wait != self.waits.get(names)]

    def lines_of_changes(self, settings, read, stories):
        """The lines for the log about what takes effect now, and about what was changed back before it did."""
        lines = []
        if names := changed_below([], self.last_good, settings):
            lines.append(f"settings changed: {', '.join(names)}")
        during = changed_names(self.last_good, settings, rows_with(EffectTime.NEXT_ROUND))
        if during and stories:
            lines.append(f"settings changed while {', '.join(stories)} is open: {', '.join(during)}")
        differ = changed_below([], self.last_good, read)
        if back := [name for name in changed_below([], self.last_read, read) if name not in differ]:
            lines.append(f"settings changed back, nothing waits for them: {', '.join(back)}")
        return lines
