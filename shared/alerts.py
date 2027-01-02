"""The one way to alert the user directly. Library only."""
import html
import json
import os
import subprocess
import tempfile
import traceback
import urllib.error
import urllib.request
from enum import StrEnum

from shared.connections import ALERT_COMMAND_TIMEOUT_SECONDS, ALERT_WEBHOOK_TIMEOUT_SECONDS
from shared.end_process_group import end_process_group
from shared.leaks import scan_text
from shared.line_breaks import with_lf_line_breaks
from shared.github.api import GitHubApp, GitHubError
from shared.github.posts import LeakFound, post_issue_or_comment
from shared.paca.links import board_links, for_github
from shared.private_file import read_private
from shared.settings import dotted

FAILURE_MAX_CHARACTERS = 120     # of what GitHub or the leak check said, in the log
# A watcher in the process group of the command for alerts runs this. Only the program that sends the alert holds the
# other end of its input, so the input ends with that program, however it ends and whichever thread sends the alert.
# It ignores SIGTERM, which a stop by systemd sends to the whole group: the command may ignore it too.
END_GROUP_AFTER_INPUT = "trap '' TERM; read input; kill -KILL 0"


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


def webhook_address(cfg):
    """The address that the webhook for alerts has now, '' without one: what stands in the file that
    watch.notify_webhook_file names, or, while that is empty, in the variable that watch.notify_webhook_env names. An
    OSError says why the file is of no use, without its path: the address itself may stand there by mistake."""
    path, variable = dotted(cfg, 'watch.notify_webhook_file'), dotted(cfg, 'watch.notify_webhook_env')
    if not path:
        return os.environ.get(variable, '') if variable else ''
    try:
        address = read_private(path)
    except OSError as exc:
        raise OSError(str(exc).replace(path, 'the file')) from None
    if not address:
        raise OSError('the file is empty')
    return address.decode(errors='replace')


def post_to_webhook(address, text):
    """'' when the webhook took the text, else how it failed: only the type of the error, whose text may have the
    address. Slack asks for &, < and > to be escaped, and shows them as they were, also in a link."""
    try:
        req = urllib.request.Request(address, data=json.dumps({'text': html.escape(text, quote=False)}).encode(),
                                     headers={'Content-Type': 'application/json'}, method='POST')
        urllib.request.urlopen(req, timeout=ALERT_WEBHOOK_TIMEOUT_SECONDS).read()
    except Exception as exc:  # noqa: BLE001 - any failure is just logged
        if isinstance(exc, urllib.error.HTTPError):
            exc.close()     # left open, Python warns about it with the server's own words
        return f'failed:{type(exc).__name__}'
    return ''


def run_alert_command(command, text):
    """Run the command for alerts with this text on its standard input. '' when it took the alert, else how it failed.
    One that does not end in time is ended, with its process group, and so is one that still runs when this program
    ends. What a command leaves behind when it ends in time runs on."""
    with tempfile.TemporaryFile() as standard_input:    # no pipe: a program that is left behind may read it later
        standard_input.write(text.encode())
        standard_input.seek(0)
        with subprocess.Popen(END_GROUP_AFTER_INPUT, shell=True, stdin=subprocess.PIPE, process_group=0) as watcher, \
                subprocess.Popen(command, shell=True, stdin=standard_input, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, process_group=watcher.pid) as shell:
            try:
                shell.wait(timeout=ALERT_COMMAND_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                return 'timed_out'
            finally:
                if shell.returncode is None:    # it still runs: the time is over, or a person pressed Ctrl-C
                    end_process_group(watcher.pid)
                watcher.kill()                  # before its input ends, or it would end what is left behind
    return f'failed:{shell.returncode}' if shell.returncode else ''


def notify_user(cfg, store, title, body, dry_run=False, link=''):
    """Alert the human directly. True when a channel took it."""
    return '' in send_to_each_channel(cfg, store, title, body, dry_run, link).values()


class AlertChannel(StrEnum):
    """Where an alert for the user goes."""
    GITHUB = 'github'       # an issue
    WEBHOOK = 'webhook'
    COMMAND = 'command'


def send_to_each_channel(cfg, store, title, body, dry_run=False, link=''):
    """An issue by the App that @-mentions the owner (GitHub sends the notification), plus an optional webhook and an
    optional command. {each AlertChannel that is set: '' when it took the alert, else how it failed}; a dry run has
    none. `link` opens the Story in Paca: it goes to the webhook and the command, and to GitHub only when the
    settings allow it and it passes the leak check."""
    text = f"@{cfg['owner_login']} {body}"
    if scan_text(text):
        text = f"@{cfg['owner_login']} {title} (details withheld by the leak check; see state/{store.name}/log.md)"
        text += f" In Paca: {link.rsplit('/', 1)[-1]}" if link else ''
    direct = f'{text} {link}' if link else text
    public = direct if board_links(cfg) and not scan_text(link) else for_github(cfg, text)
    if dry_run:
        print(f'DRY notify_user: {title}: {direct[:200]}')
        return {}
    failures = {}
    try:
        gh = GitHubApp(cfg)
        body_file = store.path('notify-body.md')
        with open(body_file, 'w') as fh:
            fh.write(public + '\n')
        failure = with_lf_line_breaks(post_alert(gh, title, with_lf_line_breaks(public + '\n'), body_file))
        failures[AlertChannel.GITHUB] = f'failed:{failure[:FAILURE_MAX_CHARACTERS]}' if failure else ''
    except SystemExit as exc:
        failures[AlertChannel.GITHUB] = f'failed:{exc}'
    try:
        address = webhook_address(cfg)
    except OSError as exc:
        address, failures[AlertChannel.WEBHOOK] = '', f'failed:watch.notify_webhook_file: {exc}'
    if address:
        failures[AlertChannel.WEBHOOK] = post_to_webhook(address, f'{title}\n{direct}')
    cmd = cfg.get('watch', {}).get('notify_command')
    if cmd:
        failures[AlertChannel.COMMAND] = run_alert_command(cmd, f'{title}\n{direct}\n')
    words = [f'{channel}_{failure}' if failure else channel for channel, failure in failures.items()]
    store.log(f'USER_ALERT {title} -> {", ".join(words)}')
    return failures
