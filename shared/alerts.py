"""The one way to alert the user directly. Library only."""
import json
import os
import subprocess
import traceback
import urllib.request

from shared.connections import ALERT_WEBHOOK_TIMEOUT_SECONDS
from shared.leaks import scan_text
from shared.line_breaks import with_lf_line_breaks
from shared.github.api import GitHubApp, GitHubError
from shared.github.posts import LeakFound, post_issue_or_comment
from shared.paca.links import board_links, for_github

FAILURE_MAX_CHARACTERS = 120     # of what GitHub or the leak check said, in the log


def post_alert(gh, title, body, body_file):
    """Post the alert as an issue. '' when GitHub took it, else why not, in the words of `devloop gh_app issue`."""
    try:
        post_issue_or_comment(gh, title, body)
    except LeakFound as leak:
        if leak.text_name == 'title':
            return 'REFUSED leak_check in --title'
        return (f"REFUSED leak_check: {', '.join(leak.kinds)} in {body_file}\nhint: remove local paths, addresses, "
                'tokens and e-mail addresses, then run the same command again')
    except GitHubError as exc:
        hint = ''
        if exc.status in (401, 403):
            hint = '\nhint: check the App permissions in docs/github-app.md and that the App is installed on the repo'
        return f'FAILED issue: {exc}{hint}'.strip()
    except Exception:  # noqa: BLE001 - the webhook and the command are still tried
        return traceback.format_exc().strip()
    return ''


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
        failure = with_lf_line_breaks(post_alert(gh, title, with_lf_line_breaks(public + '\n'), body_file))
        sent.append(f'github_failed:{failure[:FAILURE_MAX_CHARACTERS]}' if failure else 'github')
    except SystemExit as exc:
        sent.append(f'github_failed:{exc}')
    hook_env = cfg.get('watch', {}).get('notify_webhook_env') or ''
    url = os.environ.get(hook_env) if hook_env else None
    if url:
        try:
            req = urllib.request.Request(url, data=json.dumps({'text': f'{title}\n{direct}'}).encode(),
                                         headers={'Content-Type': 'application/json'}, method='POST')
            urllib.request.urlopen(req, timeout=ALERT_WEBHOOK_TIMEOUT_SECONDS).read()
            sent.append('webhook')
        except Exception as exc:  # noqa: BLE001 - any failure is just logged
            sent.append(f'webhook_failed:{type(exc).__name__}')
    cmd = cfg.get('watch', {}).get('notify_command')
    if cmd:
        res = subprocess.run(cmd, shell=True, input=f'{title}\n{direct}\n', text=True, capture_output=True)
        sent.append('command' if res.returncode == 0 else f'command_failed:{res.returncode}')
    store.log(f'USER_ALERT {title} -> {", ".join(sent)}')
    return any(channel in sent for channel in ('github', 'webhook', 'command'))
