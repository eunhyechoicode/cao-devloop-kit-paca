#!/usr/bin/env python3
"""What the kit's background processes share: a small state folder with a log, the saved team, and the
one way to alert the user directly. Library only.
"""
import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gh_app import GitHubApp  # noqa: E402
from leak_check import scan_text  # noqa: E402
from workplace import board_links, for_github  # noqa: E402


def utcnow():
    return datetime.now(timezone.utc)


class Store:
    """The folder state/<program>/ of one program, with its small JSON records and its log."""

    def __init__(self, cfg, name='watch'):
        self.name = name
        self.dir = os.path.join(cfg['state_dir'], name)
        os.makedirs(self.dir, exist_ok=True)

    def path(self, name):
        return os.path.join(self.dir, name)

    def read(self, name, default):
        try:
            with open(self.path(name)) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return default

    def write(self, name, data):
        tmp = self.path(name) + '.tmp'
        with open(tmp, 'w') as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path(name))

    def log(self, line):
        with open(self.path('log.md'), 'a') as fh:
            fh.write(f"- {utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC {line}\n")


def read_team(cfg):
    try:
        with open(os.path.join(cfg['state_dir'], 'team.json')) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def notify_user(cfg, store, title, body, dry_run=False, link=''):
    """Alert the human directly: an issue by the App that @-mentions the owner (GitHub sends the
    notification), plus an optional webhook and an optional command. True when one of them took it.
    `link` opens the Story in Paca: it goes to the webhook and the command, and to GitHub only when the
    settings allow it and it passes the leak check."""
    text = f"@{cfg['owner_login']} {body}"
    if scan_text(text):
        text = f"@{cfg['owner_login']} {title} (details withheld by the leak check; see state/{store.name}/log.md)"
        text += f" In Paca: {link.rsplit('/', 1)[-1]}" if link else ''
    direct = f'{text} {link}' if link else text
    public = direct if board_links(cfg) and not scan_text(link) else for_github(cfg, text)
    if dry_run:
        print(f'DRY notify_user: {title}: {direct[:200]}')
        return
    sent = []
    try:
        gh = GitHubApp(cfg)
        body_file = store.path('notify-body.md')
        with open(body_file, 'w') as fh:
            fh.write(public + '\n')
        res = subprocess.run([sys.executable, os.path.join(cfg['kit'], 'bin', 'gh_app.py'), 'issue',
                              '--title', title, '--body-file', body_file], capture_output=True, text=True)
        sent.append('github' if res.returncode == 0 else f"github_failed:{(res.stderr or res.stdout).strip()[:120]}")
        del gh
    except SystemExit as exc:
        sent.append(f'github_failed:{exc}')
    hook_env = cfg.get('watch', {}).get('notify_webhook_env') or ''
    url = os.environ.get(hook_env) if hook_env else None
    if url:
        try:
            req = urllib.request.Request(url, data=json.dumps({'text': f'{title}\n{direct}'}).encode(),
                                         headers={'Content-Type': 'application/json'}, method='POST')
            urllib.request.urlopen(req, timeout=15).read()
            sent.append('webhook')
        except Exception as exc:  # noqa: BLE001 - any failure is just logged
            sent.append(f'webhook_failed:{type(exc).__name__}')
    cmd = cfg.get('watch', {}).get('notify_command')
    if cmd:
        res = subprocess.run(cmd, shell=True, input=f'{title}\n{direct}\n', text=True, capture_output=True)
        sent.append('command' if res.returncode == 0 else f'command_failed:{res.returncode}')
    store.log(f'USER_ALERT {title} -> {", ".join(sent)}')
    return any(channel in sent for channel in ('github', 'webhook', 'command'))
