#!/usr/bin/env python3
"""The fixed team: seven agents in one CAO session, launched once and then only reused. The
conductor, and a developer, a reviewer and a filter for each of the two lanes (normal, hard).

  devloop team render    fill agents/profiles/*.md.tmpl into work/profiles/ (one per role)
  devloop team install   render, then `cao install` each profile (affects NEW terminals only), and name the profiles
                         that this kit used before; nothing is deleted
  devloop team up        launch the missing team ONCE; if the full team already runs, change nothing
  devloop team up --add-missing
                         the session exists but a role is gone: add only that role (asks nothing else)
  devloop team status    role, terminal id, status, model, last activity
  devloop team ids       the saved role -> terminal id map (state/team.json)

This kit never deletes, replaces or re-creates an agent on its own. `up` refuses to touch a
session that is partly there unless you pass --add-missing, and nothing else in the kit creates
terminals: no assign, no handoff, no workflows, no flows. It also stops, before anything else, when an
installed profile names a file of the kit that is gone or is from before the roles changed: `install` puts that right.
Before it starts an agent it makes ChunkHound's index in the clones, as `devloop agent_tools index` does, when
ChunkHound is switched on.

While agents run that were started with other profiles than the settings name now, `up` and `status` stop and
change nothing: `up` would start a second team beside them, and `status` would lose them from state/team.json.
`install` refuses then while a Story is open, and also when state/team.json names no agent.
When it is `team.name` that was changed, all three refuse while a Story is open, or an agent or a program of this kit
with the earlier name runs; and when only the session was changed, while the agents run in the earlier one.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
from collections import namedtuple

from shared.chunkhound.index_clones import index_clones, roles_with_chunkhound
from shared.clock import utcnow
from shared.connections import ADD_TIMEOUT_SECONDS, LAUNCH_CHECK_EVERY_SECONDS, LAUNCH_TIMEOUT_SECONDS
from shared.old_pr_watch import old_pr_watch
from shared.team.installed_profiles import (file_that_is_gone, has_profile_with_old_role, installed_profile,
                                            is_installed_for, profiles_not_used)
from shared.team.names_from_team_name import paca_receiver_name, pr_watch_name
from shared.team.record import (OLD_ROLES, OTHER_PROFILES, other_profiles, read_team, team_file,
                                terminals_with_new_roles)
from shared.team.roles import OLD_PROFILES, ROLE_ORDER, agent_name
from shared.team.story_sessions import add_session_to_open_story, keys_of_open_stories
from shared.fill_templates import render, template_path
from shared.settings import board_on, dotted, load
from shared.settings_check import require_valid
from shared.story.records import file_locked, now, open_stories, refuse_with_open_story
from shared.cao.api import Cao, CaoError
from shared.cao.token import cao_token
from shared.write_file import write_in_one_step

# A program that runs all the time: its table in the settings, its folder in services/, the variable that gives its
# start.sh another name than the settings, and what makes its name from that of the team.
Program = namedtuple('Program', 'table folder variable name_from_team_name')
PROGRAMS = (Program('watch', 'pr_watch', 'DEVLOOP_WATCH_SESSION', pr_watch_name),
            Program('paca_receiver', 'paca_receiver', 'DEVLOOP_PACA_RECEIVER_SESSION', paca_receiver_name))


def session_name(cfg):
    name = dotted(cfg, 'cao.session')
    return name if name.startswith('cao-') else f'cao-{name}'


def cao_cli():
    return shutil.which('cao') or os.path.expanduser('~/.local/bin/cao')


def cli_env(cfg):
    env = dict(os.environ)
    url = urllib.parse.urlparse(dotted(cfg, 'cao.api') or 'http://127.0.0.1:9889')
    env['CAO_API_HOST'] = url.hostname or '127.0.0.1'
    env['CAO_API_PORT'] = str(url.port or 9889)
    token_name = dotted(cfg, 'cao.token_env') or 'CAO_AUTH_LOCAL_TOKEN'
    token = cao_token(cfg)
    if token:
        env[token_name] = token
    return env


def do_render(cfg):
    out_dir = os.path.join(cfg['work_dir'], 'profiles')
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    for role in ROLE_ORDER:
        out = os.path.join(out_dir, f"{agent_name(cfg['team']['name'], role)}.md")
        with open(out, 'w') as fh:
            fh.write(render(cfg, template_path(cfg, role), role))
        paths.append(out)
        print(f'RENDERED {role} -> {out}')
    return paths


def do_install(cfg):
    refuse_changed_team(cfg)
    if other_profiles(cfg):
        refuse_with_open_story(cfg)
    if not (read_team(cfg) or {}).get('roles') and (stories := open_stories(cfg)):
        sys.exit(f"REFUSED {', '.join(stories)} is not closed, and state/team.json names no agent\n"
                 'hint: run bin/devloop team status first; when all seven are GONE there, bin/devloop team up. '
                 "When one of them stops, do what README.md says under 'If a Story is still open'")
    profiles = [agent_name(cfg['team']['name'], role) for role in ROLE_ORDER]
    others = [name for name in profiles
              if os.path.exists(installed_profile(name)) and not is_installed_for(name, cfg['kit'])]
    if others:
        sys.exit(f"REFUSED another kit's profiles have these names: {', '.join(others)}\n"
                 f'hint: {installed_profile(others[0])} names the folder of its kit. Give the team here '
                 'another team.name in workplace.local.toml. Or, when that kit is gone or was moved here, remove its '
                 'profiles: `cao profile remove <name>`')
    for path in do_render(cfg):
        res = subprocess.run([cao_cli(), 'install', path], capture_output=True, text=True, env=cli_env(cfg))
        tail = (res.stdout + res.stderr).strip().splitlines()[-1:] or ['']
        print(f"INSTALL {os.path.basename(path)} rc={res.returncode} {tail[0][:160]}")
        if res.returncode != 0:
            sys.exit(1)
    not_used = profiles_not_used(cfg)
    for name in not_used:
        print(f'NOT_USED {name}')
    if not_used:
        print('hint: this kit starts no agent with these profiles any more, and nothing was deleted. When the old '
              'session is closed and no other kit needs one, `cao profile remove <name>` removes it')
    if line := old_pr_watch(cfg):
        print(line)


def agent_names_before_change(cfg):
    """What the agents were called by the record, when `team.name` is another now. The names of an older kit are an
    update, and no change of `team.name`. A record that was written before it had the team's name gives only the names
    of its agents."""
    record = read_team(cfg) or {}
    names = {name for name in other_profiles(cfg).values() if name not in OLD_PROFILES}
    if dotted(record, 'team.name') in (None, dotted(cfg, 'team.name')):
        return names
    return names | {agent_name(record['team']['name'], role) for role in ROLE_ORDER}


def answer_of(*command):
    """What another program of this machine prints, '' when the machine has none of this name. Only for a question."""
    try:
        return subprocess.run(command, capture_output=True, text=True).stdout
    except OSError:
        return ''


def is_folder_of_kit(cfg, folder):
    try:
        return os.path.samefile(folder, cfg['kit'])
    except OSError:         # the folder is gone, or none was named
        return False


def runs_in_tmux(cfg, program, name):
    """Does this session of this kit have a pane in which start.sh started the program and which has not ended? A person
    can have a pane of their own in it, which stays when the program has ended."""
    panes = answer_of('tmux', '-u', 'list-panes', '-s', '-t', f'={name}:', '-F', '#{pane_dead} '
                      f"#{{m:*/bin/devloop' {program.folder}*,#{{pane_start_command}}}} #{{session_path}}")
    return any(pane.startswith('0 1 ') and is_folder_of_kit(cfg, pane[4:]) for pane in panes.splitlines())


def runs_as_unit(cfg, name):
    """Does this systemd unit of this kit run? It is `activating` also while systemd waits to start it again."""
    answer = answer_of('systemctl', '--user', 'show', '-p', 'ActiveState', '-p', 'WorkingDirectory', f'{name}.service')
    unit = dict(line.partition('=')[::2] for line in answer.splitlines())
    return (unit.get('ActiveState') in ('active', 'activating')
            and is_folder_of_kit(cfg, unit.get('WorkingDirectory', '')))


def programs_with_earlier_name(cfg):
    """{name: how it is stopped} of each program of this kit that still runs under the name that it had from the
    `team.name` of the record. One that workplace.local.toml names does not follow from it."""
    earlier = dotted(read_team(cfg) or {}, 'team.name')
    if earlier in (None, dotted(cfg, 'team.name')):
        return {}
    found = {}
    for program in PROGRAMS:
        if dotted(cfg.files['workplace.local.toml'], f'{program.table}.name'):
            continue
        name, ways = program.name_from_team_name(earlier), []
        if runs_in_tmux(cfg, program, name):
            ways.append(f'`{program.variable}={name} services/{program.folder}/start.sh stop`')
        if runs_as_unit(cfg, name):
            ways.append(f'`systemctl --user disable --now {name}`')
        if ways:
            found[name] = ' and '.join(ways)
    return found


def running_agents(cfg, session, names):
    """The names of those that CAO has in this session, out of these. Not by their ids: after a start that failed
    half-way the record has those of the session before."""
    return [t['agent_profile'] for t in Cao(cfg).session_terminals(session) if t.get('agent_profile') in names]


def refuse_changed_team(cfg):
    """Ends the command while something runs that was started with another `team.name` or in another session than the
    settings name now. It only reads."""
    if earlier := agent_names_before_change(cfg):
        return refuse_changed_team_name(cfg, earlier)
    refuse_changed_session(cfg)


def refuse_changed_team_name(cfg, earlier):
    stories, session, programs = open_stories(cfg), read_team(cfg)['session'], programs_with_earlier_name(cfg)
    reasons = [f"{', '.join(stories)} is not closed"] if stories else []
    reasons += [f'{name} still runs' for name in programs]
    try:
        running = running_agents(cfg, session, earlier)
        reasons += [f"{session} still has {', '.join(running)}"] if running else []
    except (CaoError, OSError) as exc:      # OSError: CAO took too long, or its token cannot be read
        if not reasons:
            raise
        reasons.append(f'the agents in {session} could not be checked: {exc}')
    if reasons:
        stops = ''.join(f'stop {name} with {how}, ' for name, how in programs.items())
        sys.exit(f"REFUSED team.name was changed, and {'; '.join(reasons)}\n"
                 'hint: nothing was changed. While a Story is open, put the earlier team.name back and let the Story '
                 f"end. Then, in this order: close the team's session in CAO, {stops}change team.name, run bin/devloop "
                 'team install, run bin/devloop team up')


def refuse_changed_session(cfg):
    """For a team with the same name. An update of the kit can change its session too: since then that follows from the
    name while the settings leave it empty."""
    session, in_settings = (read_team(cfg) or {}).get('session'), session_name(cfg)
    if session in (None, in_settings):
        return
    names = [agent_name(cfg['team']['name'], role) for role in ROLE_ORDER]
    if running := running_agents(cfg, session, names):
        sys.exit(f"REFUSED the settings name the session {in_settings}, and {session} still has {', '.join(running)}\n"
                 f'hint: nothing was changed. Close {session} in CAO between two Stories, or keep it: set cao.session '
                 f'to "{session}" in workplace.local.toml')


def stop_beside_other_profiles(cfg, cao):
    old = other_profiles(cfg)
    # An old name in the session itself counts too: the record can lack an agent, or be of an earlier team.
    if (old and any(t['id'] in old for t in cao.session_terminals(read_team(cfg)['session']))
            or any(t.get('agent_profile') in OLD_PROFILES for t in cao.session_terminals(session_name(cfg)))):
        sys.exit(f'OLD_SESSION {OTHER_PROFILES}')


def current(cfg, cao):
    by_profile = {}
    for t in cao.session_terminals(session_name(cfg)):
        by_profile.setdefault(t.get('agent_profile'), []).append(t)
    return by_profile


def save_team(cfg, cao):
    by_profile = current(cfg, cao)
    roles = {}
    for role in ROLE_ORDER:
        spec, name = cfg['team'][role], agent_name(cfg['team']['name'], role)
        found = by_profile.get(name) or []
        if found:
            roles[role] = {'id': found[0]['id'], 'profile': name, 'provider': spec['provider'],
                           'model': spec['model'], 'label': spec['label'], 'effort': spec.get('effort') or ''}
    return write_team(cfg, roles)


def save_team_name_before_start(cfg):
    """However the start ends, the record says whose agents can run in the session, also when CAO shows one only later.
    The agents of the record stay in it, unless they are of an earlier `team.name`."""
    write_team(cfg, {} if agent_names_before_change(cfg) else (read_team(cfg) or {}).get('roles') or {})


def save_started_agent(cfg, terminal_id, new_session=False):
    """As soon as an agent runs, also when the next start fails. `roles` stays as it is until all seven run: with the
    new conductor in it the receiver could hand a Story over before the others are there."""
    write_team(cfg, read_team(cfg)['roles'], [terminal_id], new_session)


def write_team(cfg, roles, started=(), new_session=False):
    """`started`: the terminals to add to those with new roles; in a new session no other agent is one of them."""
    os.makedirs(cfg['state_dir'], exist_ok=True)
    file = team_file(cfg)
    with file_locked(os.path.join(cfg['state_dir'], '.team.lock'), None):   # `status` can run beside `up`
        with_new_roles = [] if new_session else terminals_with_new_roles(cfg)
        data = {'session': session_name(cfg), 'team': {'name': dotted(cfg, 'team.name')}, 'roles': roles,
                'terminals_with_new_roles': [*with_new_roles, *started], 'saved_at': now()}
        # In one step: the receiver looks for old roles in it at any moment. The mode of a file that is there is kept,
        # but for the bits of the umask.
        write_in_one_step(file, json.dumps(data, indent=2),
                          os.stat(file).st_mode & 0o777 if os.path.exists(file) else 0o666)
    return data


def set_group(cfg, cao, terminal_id):
    group = dotted(cfg, 'cao.group')
    try:
        cao.patch(f'/terminals/{terminal_id}/group', {'group': group})
    except CaoError as exc:
        print(f'WARN group not set on {terminal_id}: {exc}')


def wait_for(cfg, cao, profile, seconds=LAUNCH_TIMEOUT_SECONDS):
    deadline = time.time() + seconds
    while time.time() < deadline:
        found = current(cfg, cao).get(profile)
        if found:
            return found[0]
        time.sleep(LAUNCH_CHECK_EVERY_SECONDS)
    return None


def running_and_missing(cfg, add_missing):
    """(CAO, the agents of the session by their profiles, the roles to start). Ends the command when something refuses
    the start."""
    problem = OLD_ROLES if has_profile_with_old_role(cfg) else file_that_is_gone(cfg, ROLE_ORDER)
    if problem:
        sys.exit(f'OLD_PROFILE {problem}')
    refuse_changed_team(cfg)        # first: without a token that can be read there is no client
    cao = Cao(cfg)
    stop_beside_other_profiles(cfg, cao)
    sess = session_name(cfg)
    have = current(cfg, cao)
    missing = [r for r in ROLE_ORDER if agent_name(cfg['team']['name'], r) not in have]
    if not missing:
        data = save_team(cfg, cao)
        print(f'UP_ALREADY {sess}: ' + ' '.join(f"{r}={v['id']}" for r, v in data['roles'].items()))
        return cao, have, missing
    if have and not add_missing:
        sys.exit(f"PARTIAL {sess}: missing {', '.join(missing)}\n"
                 'hint: nothing was changed. Find out why the agent is gone first; then run '
                 '`devloop team up --add-missing` to add only the missing role.')
    for role in missing:
        spec = cfg['team'][role]
        workdir = spec['workdir']
        if not workdir or not os.path.isdir(workdir):
            sys.exit(f'configuration_error: workdir for {role} does not exist: {workdir!r}')
    return cao, have, missing


def do_up(cfg, add_missing):
    sess = session_name(cfg)
    cao, have, missing = running_and_missing(cfg, add_missing)
    if missing and roles_with_chunkhound(cfg):
        index_clones(cfg)
        cao, have, missing = running_and_missing(cfg, add_missing)      # the index can take minutes
    if not missing:
        return
    save_team_name_before_start(cfg)
    if not have:
        first = missing.pop(0)
        spec, name = cfg['team'][first], agent_name(cfg['team']['name'], first)
        cmd = [cao_cli(), 'launch', '--agents', name, '--headless', '--auto-approve',
               '--session-name', sess[4:] if sess.startswith('cao-') else sess,
               '--working-directory', spec['workdir']]
        open_before, start = keys_of_open_stories(cfg), utcnow()
        res = subprocess.run(cmd, capture_output=True, text=True, env=cli_env(cfg))
        if res.returncode != 0:
            sys.exit(f"FAILED launch {first}: {(res.stderr or res.stdout).strip()[-400:]}")
        add_session_to_open_story(cfg, first, start, open_before)
        term = wait_for(cfg, cao, name)
        if not term:
            sys.exit(f'FAILED launch {first}: terminal did not appear in {sess}')
        save_started_agent(cfg, term['id'], new_session=True)
        set_group(cfg, cao, term['id'])
        print(f"LAUNCHED {first} {term['id']} ({spec['label']})")
    for role in missing:
        spec, open_before, start = cfg['team'][role], keys_of_open_stories(cfg), utcnow()
        try:
            term = cao.post(f'/sessions/{sess}/terminals:operator',
                            params={'agent_profile': agent_name(cfg['team']['name'], role),
                                    'working_directory': spec['workdir']},
                            timeout=ADD_TIMEOUT_SECONDS)
        except CaoError as exc:
            sys.exit(f'FAILED add {role}: {exc}')
        save_started_agent(cfg, term['id'])
        add_session_to_open_story(cfg, role, start, open_before)
        set_group(cfg, cao, term['id'])
        print(f"ADDED {role} {term['id']} ({spec['label']})")
    data = save_team(cfg, cao)
    print('TEAM ' + ' '.join(f"{r}={v['id']}" for r, v in data['roles'].items()))


def do_status(cfg):
    refuse_changed_team(cfg)
    cao = Cao(cfg)
    stop_beside_other_profiles(cfg, cao)
    data = save_team(cfg, cao)
    print(f"session {data['session']}")
    for role in ROLE_ORDER:
        info = data['roles'].get(role)
        if not info:
            print(f'  {role:22} GONE')
            continue
        t = cao.terminal(info['id'])
        model = t.get('model') or info['model']
        honored = t.get('model_honored')
        effort = cfg['team'][role].get('effort') or 'model default'
        print(f"  {role:22} {info['id']} {t.get('status'):20} {info['label']:18} model={model}"
              f"{'' if honored in (None, True) else ' (NOT honored)'} effort={effort} "
              f"last_active={t.get('last_active')}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('render')
    sub.add_parser('install')
    u = sub.add_parser('up')
    u.add_argument('--add-missing', action='store_true')
    sub.add_parser('status')
    sub.add_parser('ids')
    args = ap.parse_args()
    cfg = load()
    if args.cmd != 'ids':       # it only prints what `up` saved
        require_valid(cfg, board_on(cfg))
    if args.cmd == 'render':
        do_render(cfg)
    elif args.cmd == 'install':
        do_install(cfg)
    elif args.cmd == 'up':
        do_up(cfg, args.add_missing)
    elif args.cmd == 'status':
        do_status(cfg)
    elif args.cmd == 'ids':
        with open(team_file(cfg)) as fh:
            print(fh.read().strip())
