#!/usr/bin/env python3
"""Act on GitHub as the kit's GitHub App (the bot), not as the repository owner.

The owner's own login opens pull requests (through `gh`). Everything a reviewer says goes out as
the App: GitHub never lets an author approve their own pull request, so the App is the second
identity that makes approvals, check runs and commit statuses mean something without a second
user account. No dependencies: the App JWT is signed with the `openssl` CLI.

  devloop gh_app whoami
  devloop gh_app status   --sha SHA --context CTX --state success|failure|pending|error --description TEXT
                          [--target-url URL]
  devloop gh_app check    --sha SHA --name NAME --conclusion success|failure|neutral --title TEXT
                          --summary-file FILE [--details-url URL]
  devloop gh_app check    --sha SHA --name NAME --in-progress --title TEXT
  devloop gh_app review   --pr N --event APPROVE|REQUEST_CHANGES|COMMENT --body-file FILE --commit SHA
  devloop gh_app comment  --pr N --body-file FILE
  devloop gh_app issue    --title TEXT --body-file FILE          (reuses an open issue with the same title)
  devloop gh_app get      PATH [--paginate]                       (read-only; prints JSON)

Every text is leak-checked before it is sent (shared/leaks.py); a hit refuses the call.
The installation token is cached in state/gh-app-token.json (mode 0600) and never printed.
"""
import argparse
import json
import sys

from shared.settings import load
from shared.github.api import GitHubApp, GitHubError
from shared.github.posts import (LeakFound, post_check_run, post_commit_status, post_issue_or_comment,
                                 post_pull_request_comment, post_pull_request_review)


def _read_body(path):
    with open(path, encoding='utf-8') as fh:
        return fh.read()


def _say(text):
    print(text, flush=True)


def do_whoami(gh, args):
    session = gh.session()
    _say(json.dumps({'repo': session['repo'], 'bot_login': session['bot_login'],
                     'installation_id': session['installation_id'], 'token_expires_at': session['expires_at'],
                     'permissions': session['permissions']}, indent=2))


def do_status(gh, args):
    _say(post_commit_status(gh, args.sha, args.context, args.state, args.description, args.target_url))


def do_check(gh, args):
    if args.in_progress:
        _say(post_check_run(gh, args.sha, args.name, args.title, 'Running.', details_url=args.details_url))
        return
    if not args.conclusion or not args.summary_file:
        sys.exit('check needs --conclusion and --summary-file (or --in-progress)')
    _say(post_check_run(gh, args.sha, args.name, args.title, _read_body(args.summary_file), args.conclusion,
                        args.details_url))


def do_review(gh, args):
    _say(post_pull_request_review(gh, args.pr, args.event, _read_body(args.body_file), args.commit))


def do_comment(gh, args):
    _say(post_pull_request_comment(gh, args.pr, _read_body(args.body_file)))


def do_issue(gh, args):
    _say(post_issue_or_comment(gh, args.title, _read_body(args.body_file)))


def do_get(gh, args):
    print(json.dumps(gh.get(args.path, paginate=args.paginate), indent=2, ensure_ascii=False))


COMMANDS = {'whoami': do_whoami, 'status': do_status, 'check': do_check, 'review': do_review, 'comment': do_comment,
            'issue': do_issue, 'get': do_get}


def leak_refusal(leak, path=None):
    """The words for a refused text: they name its file, or else its argument, which is called like the text."""
    if not path:
        return f"REFUSED leak_check in --{leak.text_name.replace('_', '-')}"
    return (f"REFUSED leak_check: {', '.join(leak.kinds)} in {path}\nhint: remove local paths, addresses, "
            f'tokens and e-mail addresses, then run the same command again')


def github_failure(command, error):
    """The words for a GitHubError on the way of this command."""
    hint = ''
    if error.status in (401, 403):
        hint = '\nhint: check the App permissions in docs/github-app.md and that the App is installed on the repo'
    return f'FAILED {command}: {error}{hint}'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('whoami')
    s = sub.add_parser('status')
    s.add_argument('--sha', required=True)
    s.add_argument('--context', required=True)
    s.add_argument('--state', required=True, choices=['success', 'failure', 'pending', 'error'])
    s.add_argument('--description', required=True)
    s.add_argument('--target-url')
    c = sub.add_parser('check')
    c.add_argument('--sha', required=True)
    c.add_argument('--name', required=True)
    c.add_argument('--title', required=True)
    c.add_argument('--conclusion', choices=['success', 'failure', 'neutral'])
    c.add_argument('--summary-file')
    c.add_argument('--details-url')
    c.add_argument('--in-progress', action='store_true')
    r = sub.add_parser('review')
    r.add_argument('--pr', required=True, type=int)
    r.add_argument('--event', required=True, choices=['APPROVE', 'REQUEST_CHANGES', 'COMMENT'])
    r.add_argument('--body-file', required=True)
    r.add_argument('--commit', required=True)
    m = sub.add_parser('comment')
    m.add_argument('--pr', required=True, type=int)
    m.add_argument('--body-file', required=True)
    i = sub.add_parser('issue')
    i.add_argument('--title', required=True)
    i.add_argument('--body-file', required=True)
    g = sub.add_parser('get')
    g.add_argument('path')
    g.add_argument('--paginate', action='store_true')
    args = ap.parse_args()

    gh = GitHubApp(load())
    try:
        COMMANDS[args.cmd](gh, args)
    except LeakFound as leak:
        sys.exit(leak_refusal(leak, getattr(args, f'{leak.text_name}_file', None)))
    except GitHubError as exc:
        sys.exit(github_failure(args.cmd, exc))
