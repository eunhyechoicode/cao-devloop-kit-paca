"""The settings for a program that runs all the time, read again at each of its rounds: one look of devloop-pr-watch, or
one time that the receiver looks for work. A person changes workplace.local.toml, and the program goes on with the new
values; while the files are wrong, it goes on with the last good ones. Library only.

What it knows is only in memory: a program that starts takes the files as they are.
"""
import copy
from collections import namedtuple
from enum import StrEnum

from shared.alerts import notify_user
from shared.settings import BOARD_TABLES, WrongSettingsFile, dotted, read_settings, toml_name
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

# When a change takes effect, for a setting or a whole table, which then waits as a whole. What is not here takes effect
# at the next round; the two that are here with that time get a line in the log that names the open Story.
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

# A change that waits: the values that it brings, and the Stories that were open when it was seen.
Wait = namedtuple('Wait', 'values stories')


def rows_with(time):
    """The names in EFFECTS with this time."""
    return [name for name, effect in EFFECTS.items() if effect.time == time]


def next_story_groups(old, new):
    """The rows for the next Story, in groups that wait as one because the check compares what is in them. paca.enabled
    decides what may stand in all tables of the board: when it changes, they are one group."""
    together = ('paca.members', 'paca.accounts')
    if dotted(old, 'paca.enabled') != dotted(new, 'paca.enabled'):
        together = BOARD_TABLES
    return [together, *((name,) for name in rows_with(EffectTime.NEXT_STORY)
                        if name not in together and name.split('.')[0] not in together)]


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
    is wrong with them. `settings` are those of the start, from load()."""

    def __init__(self, settings, store, check):
        self.last_good, self.store, self.check = settings, store, check
        self.last_read = settings       # the last good reading, also with what waits
        self.waits = {}                 # {group of rows: Wait}
        self.what_is_wrong, self.user_knows = '', False

    def settings_for_this_round(self):
        """Read the files. Returns the new settings, or the last good ones as a whole when something is wrong. What it
        has returned is never changed afterwards."""
        try:
            read = read_settings(self.last_good['kit'])
        except WrongSettingsFile as exc:
            return self.stay_with_last_good(' '.join(str(exc).splitlines()))
        stories = list(open_stories(self.last_good))
        settings = copy.deepcopy(read)
        lines = self.hold_until_restart(settings, read)
        waits, lines_of_waits = self.hold_until_next_story(settings, stories)
        if errors := self.check(settings):
            return self.stay_with_last_good('; '.join(errors))
        if self.what_is_wrong:
            self.store.log('the settings are good again')
        for line in self.lines_of_changes(settings, read, stories) + lines + lines_of_waits:
            self.store.log(line)
        self.last_good, self.last_read, self.waits = settings, read, waits
        self.what_is_wrong, self.user_knows = '', False
        return settings

    def stay_with_last_good(self, what_is_wrong):
        """The log gets each new error once, the user one alert until the files are good again. The alert has no
        detail: it goes to GitHub."""
        if what_is_wrong != self.what_is_wrong:
            self.store.log(f'the settings are wrong, the last good ones stay: {what_is_wrong}')
            self.what_is_wrong = what_is_wrong
        if not self.user_knows:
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
        """Returns {group of rows: Wait} of what waits, and the lines for the log about what is new in it."""
        waits, lines = {}, []
        for rows in next_story_groups(self.last_good, settings):
            names = changed_names(self.last_good, settings, rows)
            wait = Wait([dotted(settings, row) for row in rows], stories)
            seen = self.waits.get(rows)
            if seen and seen.values == wait.values:
                wait = seen
            if not names or not set(wait.stories) & set(stories):
                continue
            waits[rows] = wait
            if wait is not seen:
                lines.append(f"{', '.join(names)}: the change waits until {', '.join(stories)} is closed")
            for row in rows:
                keep_value(settings, row, self.last_good)
        return waits, lines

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
