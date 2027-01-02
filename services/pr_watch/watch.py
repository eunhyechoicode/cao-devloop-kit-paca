#!/usr/bin/env python3
"""devloop-pr-watch: the poll of GitHub and of the team's agents. Zero model tokens. The receiver reads the board at an
interval too: docs/connections.md has every connection of the kit. Every watch.interval_seconds devloop-pr-watch

  1. has the merge gate decide again for every Story whose auto-merge is on, also when the Story has ended;
     the gate turns it off when it must not stay on (`devloop merge_gate --guard`),
  2. reads every team agent's status, output counter and inbox from the CAO server,
  3. reads GitHub for the Story pull requests (read-only, as the App),
  4. wakes the conductor with one message when something real happened, and
  5. alerts you directly when the team stands still although there is a Story to do (standstill.py),
     when the conductor itself is in trouble, when a Story stopped and
     waits for a person, when auto-merge was turned off or could not be checked, or when
     devloop-pr-watch cannot reach GitHub or CAO several times in a row.

  devloop pr_watch run [--dry-run]     loop forever (systemd runs this); without --dry-run it reads the settings again
                                       before each look
  devloop pr_watch once [--dry-run]    one tick, then exit; --dry-run delivers and notifies nothing
  devloop pr_watch test-notify         send one test alert through every configured user channel and print which took
                                       it; an error when none did

It never creates, restarts or deletes an agent, and never writes to GitHub except the alert
issue and, through the gate, to turn auto-merge off: it never arms and never merges. GitHub can still
merge between two looks. Repeated findings are sent once, then again only every renotify_seconds while
they last; a stopped Story and a standstill every remind_seconds, auto-merge that was turned off once.
No alert comes when both programs are dead, the machine is off or no channel works.
While no Story goes on, because every open one is stopped or none is open, the conductor gets a HEALTH
line that stays the same only once, and once more as soon as a Story goes on.
An alert that no channel took is sent again at the next tick.
Wakes are written ahead to state/devloop-pr-watch/pending.jsonl and removed only after CAO confirms them,
so a restart can repeat a wake but never lose one.

Only `run` without --dry-run counts as the program that runs: it holds watch.lock, and writes its heartbeat at its start
and after each look (shared/program_state.py). `once` and a dry run that loops do neither. No two of the three run at
the same time.
"""
import argparse
import json
import os
import subprocess
import sys
import time

from shared.connections import GATE_SECONDS
from shared.paca.links import task_link
from shared.settings import board_on, load
from shared.settings_check import errors_and_empty
from shared.cao.api import Cao, CaoError
from shared.github.api import GitHubApp, GitHubError
from shared.alerts import notify_user, send_to_each_channel
from shared.clock import time_text, utcnow
from shared.reread_settings import SettingsReader
from shared.store import Store
from shared.old_pr_watch import old_pr_watch
from shared.program_state import PR_WATCH, STOPPED_BY_PERSON, begin_to_run, take_lock_or_exit, write_heartbeat
from shared.paca.statuses import BoardStatus
from shared.team.clearing_state import read_clearing_file
from shared.team.record import read_team
from shared.team.roles import TeamRole, agent_name
from shared.story.claims import Claims
from shared.story.next_step import closed_as
from shared.story.status import CLOSED, StoryState
from shared.github.checks import required_contexts
from shared.github.merge_decision import AUTO_MERGE_IS_NOT_ON, EXIT_CODES, Decision
from shared.story.records import open_stories, records, unreadable_record
from shared.why_program_ended import note_why_program_ended
from shared.write_file import write_in_one_step
from services.pr_watch.health import evaluate, parse_ts
from services.pr_watch.github_poll import diff, snapshot
from services.pr_watch.standstill import (ReceiverNotes, StandstillKind, find_idle_team,
                                          find_standstills_of_open_stories, is_any_processing, parse_time)

SENDER = 'devloop-pr-watch'
RECEIVER = 'devloop-paca-receiver'      # its folder in state/, which is only read here


# ---------------------------------------------------------------------------------------
def story_records(cfg):
    """{key: record} of every Story, also of those that ended. An unreadable one is left out."""
    return {key: data for key, data in records(cfg).items() if data != unreadable_record(key)}


def ask_gate(cfg, story, dry_run):
    """(exit code, what the gate said). A dry run only has it decide."""
    cmd = [sys.executable, os.path.join(cfg['kit'], 'bin', 'devloop'), 'merge_gate', '--story', story]
    try:
        res = subprocess.run(cmd + ([] if dry_run else ['--guard']), capture_output=True, text=True,
                             timeout=GATE_SECONDS)
    except subprocess.TimeoutExpired:
        return None, f'no answer in {GATE_SECONDS} seconds'
    return res.returncode, '; '.join(res.stdout.splitlines() + res.stderr.splitlines()[-1:])[:300]


def armed_stories(cfg, store, alerts, counters, now, renotify, dry_run=False):
    """The gate looks again at every Story whose record says that auto-merge is on. Returns the alert keys of
    all that was found, and (key, wake line, title, body) of what is to be told now: a turn-off once, read
    from the record so that no crash loses it; a gate that could not look, every `renotify` seconds."""
    keys, new, in_use = [], [], 0
    for story, data in story_records(cfg).items():
        if not data.get('armed') or data.get('merged'):
            continue
        code, said = ask_gate(cfg, story, dry_run)
        if dry_run:
            print(f'DRY gate {story}: {said}')
            continue
        store.log(f'gate {story}: {said}')
        if code == EXIT_CODES[Decision.HOLD] and AUTO_MERGE_IS_NOT_ON in said:
            continue        # the gate did look: only the record does not say yet that auto-merge is off
        if code == EXIT_CODES[Decision.HOLD]:        # with --guard only for record_in_use: the next look tries again
            in_use = counters.get('record_in_use', 0) + 1
        if code == 0 or (code == EXIT_CODES[Decision.HOLD] and in_use < 2):
            continue
        keys.append(f'gate:{story}:{code}')     # a record in use must not hide a failure
        if due(alerts, keys[-1], now, renotify):
            new.append((keys[-1], f"- GATE not_checked: {story} pr#{data['pr']} auto-merge is on: {said}",
                        f'[devloop] {story}: auto-merge is on and the gate cannot check it',
                        f"Auto-merge is on for pull request #{data['pr']} ({story}), and the gate could not check it "
                        f'or turn it off: {said}. GitHub can merge it. If it must not, turn auto-merge off there.'))
    counters['record_in_use'] = in_use
    for story, data in story_records(cfg).items():
        off = data.get('turned_off')
        if not off:
            continue
        keys.append(f"gate:{story}:{off['at']}")
        if keys[-1] not in alerts:
            why = off['why'] + (f' ({closed_as(data)})' if data['state'] in CLOSED else '')
            new.append((keys[-1], f"- GATE turned_off: {story} pr#{data['pr']} {why}",
                        f'[devloop] {story}: auto-merge is not on any more',
                        f"Auto-merge was on for pull request #{data['pr']} ({story}). The gate looked again and "
                        f'decided `{why}`, so it is not on any more. The conductor decides what follows.'))
    return keys, new


def watched_prs(cfg, gh):
    """Open PRs recorded by the conductor, plus the owner's open story/* PRs it has not recorded.
    The pull request of a Story that was given up wakes nobody."""
    numbers, given_up = set(), set()
    for story in story_records(cfg).values():
        if story.get('pr') and story.get('state') == StoryState.PULL_REQUEST:
            numbers.add(int(story['pr']))
        elif story.get('pr') and story.get('state') == StoryState.ABANDONED:
            given_up.add(int(story['pr']))
    for pr in gh.get('pulls?state=open&per_page=50'):
        if (pr.get('user') or {}).get('login') == cfg['owner_login'] and pr['head']['ref'].startswith('story/'):
            numbers.add(int(pr['number']))
    return sorted(numbers - given_up)


def required_checks(cfg, gh):
    """The same checks the merge gate waits for."""
    try:
        branch = gh.get(f"branches/{cfg['base_branch']}")
    except GitHubError:
        branch = {}
    return required_contexts(branch, cfg)


def stories_that_go_on(cfg):
    """The keys of the open Stories that are not stopped. One whose record cannot be read counts."""
    return [key for key, data in open_stories(cfg).items() if not data.get('blocked')]


def open_story_note(cfg):
    """What to do on the board when the conductor cannot: it is the only one that changes it."""
    keys = stories_that_go_on(cfg)
    if not keys:
        return ''
    note = f" {', '.join(keys)} is open."
    if board_on(cfg):
        refinement = cfg['paca']['statuses'][BoardStatus.REFINEMENT]
        note += (f' If it cannot go on, set it to {refinement} in Paca, with a comment that '
                 'says AGENT_FAILURE and which status it had. Set that status again before the conductor goes on.')
    return note


def stopped_stories(cfg, stories, alerts, now, remind):
    """The Stories that stopped and wait for a person: (the alert key of each, the alerts that are
    due). A key names the Story and the time it stopped, so each stop is told at once. The link to
    the Story in Paca stands beside the text, because not every channel may carry it."""
    keys, new = [], []
    for story, data in stories.items():
        stop = data.get('blocked')
        if not stop:
            continue
        key = f"story:{story}:{stop.get('at')}"
        keys.append(key)
        if due(alerts, key, now, remind):
            where = f" Pull request #{stop['pr']}." if stop.get('pr') else ''
            link = task_link(cfg, story)
            new.append((key, f"[devloop] {story} stopped: {stop.get('reason')}",
                        f"{story} stopped with `{stop.get('reason')}` at step `{stop.get('step')}`: {stop.get('note')}"
                        f'{where} It stays stopped until a person answers the conductor.'
                        + (f' In Paca: {story}' if link else ''), *([link] if link else [])))
    return keys, new


def read_receiver_file(cfg, name):
    """{} also when the file is missing or broken."""
    try:
        with open(os.path.join(cfg['state_dir'], RECEIVER, name)) as fh:
            content = json.load(fh)
    except (OSError, ValueError):
        return {}
    return content if isinstance(content, dict) else {}


def end_of(counters, cause, lasts, now):
    """When this cause ended: at the first look without it. None while it lasts, and when it never was there. The
    counters keep it, so a restart does not lose it."""
    if lasts:
        counters[cause] = 'lasts'
    elif counters.get(cause) == 'lasts':
        counters[cause] = now.isoformat()
    return None if lasts else parse_ts(counters.get(cause))


def last_action(cfg):
    path = os.path.join(cfg['state_dir'], 'conductor-last-action')
    try:
        with open(path) as fh:
            return parse_ts(fh.read().strip())
    except OSError:
        return None


# ---------------------------------------------------------------------------------------
def flush_pending(cfg, store, cao, conductor_id, dry_run=False):
    path = store.path('pending.jsonl')
    if not os.path.exists(path):
        return True
    with open(path) as fh:
        lines = [ln for ln in fh.read().splitlines() if ln.strip()]
    if dry_run:
        for line in lines:
            print(f"DRY deliver to conductor:\n{json.loads(line)['message']}")
        return True
    while lines:
        msg = json.loads(lines[0])['message']
        try:
            ok, _ = cao.deliver(conductor_id, SENDER, msg)
        except (CaoError, OSError) as exc:      # OSError: CAO hangs, or hangs up
            store.log(f'deliver failed: {exc}')
            ok = False
        if not ok:
            break
        lines.pop(0)
        store.log('delivered a wake to the conductor')
        write_in_one_step(path, ''.join(ln + '\n' for ln in lines))
    return not lines


def queue_wake(store, message):
    with open(store.path('pending.jsonl'), 'a') as fh:
        fh.write(json.dumps({'at': utcnow().isoformat(), 'message': message}, ensure_ascii=False) + '\n')
        fh.flush()
        os.fsync(fh.fileno())


def due(alerts, key, now, renotify):
    last_sent = parse_time(alerts.get(key, {}).get('last_sent'))
    if not last_sent:       # it is new, or its time cannot be read
        return True
    return (now - last_sent).total_seconds() >= renotify


# ---------------------------------------------------------------------------------------
class Look:
    """One look is all that devloop-pr-watch does each time, every watch.interval_seconds. This is what its steps
    share: what it read at its start, and what the steps found for the last two to send and to save."""

    def __init__(self, cfg, store, dry_run):
        self.cfg, self.store, self.dry_run = cfg, store, dry_run
        self.now = utcnow()
        self.renotify, self.remind = cfg['watch']['renotify_seconds'], cfg['watch']['remind_seconds']
        self.counters = store.read('counters.json', {'github_errors': 0, 'cao_errors': 0})
        # {key: when it was sent first and last}. The one of a HEALTH line for the conductor also has its `terminal`,
        # and in `story_went_on` whether a Story went on when it was sent last.
        self.alerts = store.read('alerts.json', {})
        self.team = read_team(cfg)
        self.cao = self.conductor_id = None     # check_agent_health() sets both, cao not when its token is refused
        self.story_goes_on = self.agents_were_read = False      # check_agent_health() sets both
        self.agents = self.pull_requests = None         # the snapshots of this look, when they could be read
        self.open_stories = {}                          # find_stopped_stories() reads them
        self.wake_lines, self.user_alerts = [], []      # for the conductor, and for the user
        self.health_lines = {}                          # {key: terminal} of the HEALTH lines among the wake_lines
        self.active = set()                             # the key of all that was found, also when it is not sent again


def look_once(cfg, store, dry_run=False):
    """One look. Returns its lines for the conductor and its alerts for the user."""
    look = Look(cfg, store, dry_run)
    ask_gate_about_armed_stories(look)      # before anything that can fail
    check_agent_health(look)
    read_pull_requests(look)
    find_stopped_stories(look)
    find_standstills(look)
    deliver_and_alert(look)
    save_for_next_look(look)
    return look.wake_lines, look.user_alerts


def ask_gate_about_armed_stories(look):
    keys, new = armed_stories(look.cfg, look.store, look.alerts, look.counters, look.now, look.renotify, look.dry_run)
    look.active.update(keys)
    for key, line, title, body in new:
        look.wake_lines.append(line)
        look.user_alerts.append((key, title, body))


def check_agent_health(look):
    cfg, store, counters, alerts, now = look.cfg, look.store, look.counters, look.alerts, look.now
    team = look.team or {}
    roles = {r: v['id'] for r, v in (team.get('roles') or {}).items()}
    look.conductor_id = conductor_id = roles.get(TeamRole.CONDUCTOR)    # also without cao: the messages wait then
    look.story_goes_on = bool(stories_that_go_on(cfg))
    try:
        look.cao = cao = Cao(cfg)      # not before the gate was asked: a wrong setting makes it fail
        if not roles:
            store.log('no state/team.json yet: run bin/devloop team up')
            return
        present = {t['id'] for t in cao.session_terminals(team['session'])}
        terminals, inbox_to, inbox_from = {}, {}, {}
        for role, tid in roles.items():
            terminals[tid] = cao.terminal(tid) if tid in present else None
            inbox_to[role] = cao.inbox(tid, limit=30) if tid in present else []
        if conductor_id in present:
            for role, tid in roles.items():
                if role != TeamRole.CONDUCTOR:
                    inbox_from[role] = cao.inbox(conductor_id, limit=10, sender_id=tid)
        findings, snaps = evaluate(roles, terminals, inbox_to, inbox_from, last_action(cfg),
                                   store.read('agents.json', {}), now, cfg['watch'])
        if not look.dry_run:
            store.write('agents.json', snaps)
        counters['cao_errors'] = 0
        look.agents_were_read, look.agents = True, snaps
    except (CaoError, OSError) as exc:
        counters['cao_errors'] += 1
        findings = []
        store.log(f'CAO read failed ({counters["cao_errors"]}): {exc}')
        if counters['cao_errors'] >= 2:
            key = 'watch:cao_unreachable'
            look.active.add(key)
            if due(alerts, key, now, look.renotify):
                look.user_alerts.append((key, '[devloop] devloop-pr-watch cannot reach the CAO server',
                                         f'devloop-pr-watch could not read the CAO server {counters["cao_errors"]} '
                                         f'times in a row ({getattr(exc, "status", exc)}). '
                                         'The agents cannot be checked or woken.'))
    for f in findings:
        key = f"health:{f['role']}:{f['kind']}"
        look.active.add(key)
        if not finding_is_due(look, key, f['terminal']):
            continue
        if f['route'] == 'user':
            look.user_alerts.append((key, '[devloop] the conductor needs attention',
                                     f"{agent_name(cfg['team']['name'], f['role'])} ({f['terminal']}) is "
                                     f"`{f['kind']}`: {f['detail']}. "
                                     f"Open its window in session `{team['session']}`, or the CAO web UI, and check "
                                     f'it. devloop-pr-watch will not restart or replace it.{open_story_note(cfg)}'))
        else:
            look.wake_lines.append(f"- HEALTH {f['role']} {f['terminal']} {f['kind']}: {f['detail']}")
            look.health_lines[key] = f['terminal']


def finding_is_due(look, key, terminal):
    """A finding about an agent. While no Story goes on the conductor cannot do more about it than the first time."""
    sent = look.alerts.get(key, {})
    if 'terminal' not in sent:      # it is new, for the user, or was sent by a kit that did not keep the terminal
        return due(look.alerts, key, look.now, look.renotify)
    if look.story_goes_on:
        return not sent['story_went_on'] or due(look.alerts, key, look.now, look.renotify)
    return sent['terminal'] != terminal


def read_pull_requests(look):
    cfg, store, counters = look.cfg, look.store, look.counters
    try:
        gh = GitHubApp(cfg)
        required = required_checks(cfg, gh)
        prev_all = store.read('github.json', {})
        cur_all = {}
        waits = {d.get('pr'): d.get('gate_wait') for d in open_stories(cfg).values() if d.get('pr')}
        for n in watched_prs(cfg, gh):
            cur = snapshot(gh, n, cfg, gh.bot_login, required)
            cur['gate_wait'] = waits.get(n)
            for e in diff(prev_all.get(str(n)), cur):
                look.wake_lines.append(f"- GITHUB {e['kind']}: {e['detail']}")
            cur_all[str(n)] = cur
        if not look.dry_run:
            store.write('github.json', cur_all)
        counters['github_errors'], look.pull_requests = 0, cur_all
    except (GitHubError, OSError, SystemExit) as exc:     # OSError: GitHub hangs, or hangs up
        counters['github_errors'] += 1
        store.log(f'GitHub poll failed ({counters["github_errors"]}): {exc}')
        if counters['github_errors'] >= cfg['watch']['poll_error_limit']:
            key = 'watch:github_errors'
            look.active.add(key)
            if due(look.alerts, key, look.now, look.renotify):
                look.user_alerts.append((key, '[devloop] devloop-pr-watch cannot read GitHub',
                                         f"devloop-pr-watch failed to read GitHub {counters['github_errors']} times in "
                                         f'a row: {exc}'))


def find_stopped_stories(look):
    look.open_stories = open_stories(look.cfg)
    keys, new = stopped_stories(look.cfg, look.open_stories, look.alerts, look.now, look.remind)
    look.active.update(keys)
    look.user_alerts.extend(new)


def find_standstills(look):
    """What cannot be decided in this look counts as it was."""
    try:
        found, undecided = read_and_find_standstills(look)
    except Exception as exc:  # noqa: BLE001 - files and settings that nobody checked must not end the other alerts
        look.store.log(f'whether the team stands still is not known: {type(exc).__name__}: {exc}')
        found, undecided = [], set(StandstillKind)
    look.active.update(key for key in look.alerts if key.partition(':')[0] in undecided)
    for standstill in found:
        look.active.add(standstill.key)
        if not standstill.is_told and due(look.alerts, standstill.key, look.now, look.remind):
            look.user_alerts.append((standstill.key, standstill.title, standstill.body))


def read_and_find_standstills(look):
    cfg, now = look.cfg, look.now
    receiver_is_stopped = os.path.exists(os.path.join(cfg['state_dir'], RECEIVER, STOPPED_BY_PERSON))
    unpaused_at = end_of(look.counters, 'paused', cfg.get('paused'), now)
    receiver_started_at = end_of(look.counters, 'receiver_stopped_by_person', receiver_is_stopped, now)
    worked_until = None if look.agents is None else end_of(look.counters, 'an_agent_is_processing',
                                                           is_any_processing(look.agents), now)
    if cfg.get('paused'):
        return [], set()
    if look.open_stories:
        return find_standstills_of_open_stories(look.open_stories, look.agents, look.pull_requests, look.active,
                                                unpaused_at, worked_until, now, cfg['watch'])
    if receiver_is_stopped:
        return [], set()
    notes = ReceiverNotes(*(read_receiver_file(cfg, name) for name in ('last_pass.json', 'waits.json', 'alerts.json')),
                          read_clearing_file(cfg), Claims(cfg).given())
    failing_at, about = notes.alerts.get('failing'), str(notes.last_pass.get('problem') or '').partition(' ')[0]
    if about and look.counters.get('failing_alert_at') != failing_at:       # the receiver has one key for all errors
        look.counters.update(failing_alert_at=failing_at, failing_alert_about=about)
    elif about and look.counters.get('failing_alert_about') != about:
        notes.alerts.pop('failing', None)
    return find_idle_team(notes, records(cfg), bool((look.team or {}).get('roles')), look.agents, look.active,
                          max(filter(None, (unpaused_at, receiver_started_at)), default=None), now, cfg)


def deliver_and_alert(look):
    cfg, store, dry_run, alerts, now = look.cfg, look.store, look.dry_run, look.alerts, look.now
    if look.wake_lines:     # also without a conductor in the team's record: they wait then
        message = ('DEVLOOP WATCH ' + time_text(now) + '\n' + '\n'.join(look.wake_lines) +
                   '\nHandle these per agents/playbooks/conductor.md "Watch messages". This message is from '
                   'devloop-pr-watch, not an agent: do not reply to it.')
        if dry_run:
            print(f'DRY wake:\n{message}')
        else:
            queue_wake(store, message)
            for key, terminal in look.health_lines.items():
                alerts[key] = {'first': alerts.get(key, {}).get('first', now.isoformat()), 'last_sent': now.isoformat(),
                               'terminal': terminal, 'story_went_on': look.story_goes_on}
    if look.conductor_id and (look.cao or dry_run):     # a dry run only prints what waits, also without cao
        flush_pending(cfg, store, look.cao, look.conductor_id, dry_run)
    for key, title, body, *link in look.user_alerts:
        if notify_user(cfg, store, title, body, dry_run, *link):       # else it is due again at the next look
            alerts[key] = {'first': alerts.get(key, {}).get('first', now.isoformat()), 'last_sent': now.isoformat()}


def save_for_next_look(look):
    """The alerts without those that are resolved, and the counters; and the look's line in the log. A dry run only
    logs."""
    store, alerts = look.store, look.alerts
    for key in list(alerts):
        if key not in look.active and not may_still_last(look, key):
            store.log(f'RESOLVED {key}')
            del alerts[key]
    if not look.dry_run:
        store.write('alerts.json', alerts)
        store.write('counters.json', look.counters)
    store.log(f"tick: wake_lines={len(look.wake_lines)} user_alerts={len(look.user_alerts)} active={len(look.active)}"
              f"{' (dry run)' if look.dry_run else ''}")


def may_still_last(look, key):
    """A HEALTH line of which nothing is known, as the agents could not be read. While no Story goes on it is not taken
    for resolved: the conductor would get it again."""
    return 'terminal' in look.alerts[key] and not look.agents_were_read and not look.story_goes_on


def watch_errors(cfg):
    """The check of the start and of each reading again: only the settings of its own table."""
    return errors_and_empty(cfg, 'watch')[0]


def settings_for_this_look(settings_reader, store):
    """The last good settings also when the reading itself fails."""
    try:
        return settings_reader.settings_for_this_round()
    except Exception as exc:  # noqa: BLE001 - whatever it is, the last good settings are there
        store.log(f'the settings were not read again, the last good ones stay: {type(exc).__name__}: {exc}')
        return settings_reader.last_good


@note_why_program_ended
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['run', 'once', 'test-notify'])
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()
    cfg = load()
    if errors := watch_errors(cfg):
        sys.exit('configuration_error:\n' + '\n'.join(f'- {e}' for e in errors))
    store = Store(cfg, 'devloop-pr-watch')
    if args.cmd == 'test-notify':
        failures = send_to_each_channel(
            cfg, store, '[devloop] devloop-pr-watch test alert',
            'This is a test of the direct alert channel. Close this issue when you have seen it.')
        for channel, failure in failures.items():
            in_one_line = ' '.join(failure.split())
            print(f'{channel} did not take the alert: {in_one_line}' if failure else f'{channel} took the alert')
        if '' not in failures.values():
            sys.exit('no channel took the alert; see state/devloop-pr-watch/log.md')
        return
    if args.cmd == 'once' and args.dry_run:
        # A dry run reads everything and changes nothing, so it may run next to the loop.
        lines, alerts = look_once(cfg, store, dry_run=True)
        print(f'dry tick done: {len(lines)} wake line(s), {len(alerts)} user alert(s)')
        return
    if old := old_pr_watch(cfg):
        sys.exit(old)
    # Also for `once` and a dry run. They leave watch.lock alone, by which others would take them for the program.
    look_lock = take_lock_or_exit(store, PR_WATCH, 'look.lock')  # noqa: F841 - both are held until the process ends
    if args.cmd == 'once':
        lines, alerts = look_once(cfg, store, args.dry_run)
        print(f'tick done: {len(lines)} wake line(s), {len(alerts)} user alert(s)')
        return
    if not args.dry_run:
        lock = begin_to_run(store, PR_WATCH)  # noqa: F841
    store.log(f"devloop-pr-watch started, interval {cfg['watch']['interval_seconds']}s")
    settings_reader = SettingsReader(cfg, store, watch_errors)
    while True:
        try:
            if not args.dry_run:        # which alerts nobody, not of a wrong file either
                cfg = settings_for_this_look(settings_reader, store)
            look_once(cfg, store, args.dry_run)
            if not args.dry_run:
                write_heartbeat(store)
        except Exception as exc:  # noqa: BLE001 - one bad look must not end the loop
            store.log(f'tick crashed: {type(exc).__name__}: {exc}')
        time.sleep(cfg['watch']['interval_seconds'])
