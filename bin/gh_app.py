#!/usr/bin/env python3
"""Act on GitHub as the kit's GitHub App (the bot), not as the repository owner.

The owner's own login opens pull requests (through `gh`). Everything a reviewer says goes out as
the App: GitHub never lets an author approve their own pull request, so the App is the second
identity that makes approvals, check runs and commit statuses mean something without a second
user account. No dependencies: the App JWT is signed with the `openssl` CLI.

  gh_app.py whoami
  gh_app.py status   --sha SHA --context CTX --state success|failure|pending|error --description TEXT [--target-url URL]
  gh_app.py check    --sha SHA --name NAME --conclusion success|failure|neutral --title TEXT --summary-file FILE [--details-url URL]
  gh_app.py check    --sha SHA --name NAME --in-progress --title TEXT
  gh_app.py review   --pr N --event APPROVE|REQUEST_CHANGES|COMMENT --body-file FILE --commit SHA
  gh_app.py comment  --pr N --body-file FILE
  gh_app.py issue    --title TEXT --body-file FILE          (reuses an open issue with the same title)
  gh_app.py get      PATH [--paginate]                       (read-only; prints JSON)

Every body is leak-checked before it is sent (bin/leak_check.py); a hit refuses the call.
The installation token is cached in state/gh-app-token.json (mode 0600) and never printed.
"""
import argparse
import json
import os
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from workplace import load  # noqa: E402
from leak_check import scan_text  # noqa: E402
from shared.github.api import GitHubApp, GitHubError  # noqa: E402


def _read_body(path):
    with open(path, encoding='utf-8') as fh:
        body = fh.read()
    hits = scan_text(body)
    if hits:
        kinds = ', '.join(sorted({k for k, _ in hits}))
        sys.exit(f'REFUSED leak_check: {kinds} in {path}\nhint: remove local paths, addresses, '
                 f'tokens and e-mail addresses, then run the same command again')
    return body


def _say(text):
    print(text, flush=True)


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

    cfg = load()
    gh = GitHubApp(cfg)
    try:
        if args.cmd == 'whoami':
            s = gh.session()
            _say(json.dumps({'repo': s['repo'], 'bot_login': s['bot_login'], 'installation_id': s['installation_id'],
                             'token_expires_at': s['expires_at'], 'permissions': s['permissions']}, indent=2))
        elif args.cmd == 'status':
            if scan_text(args.description):
                sys.exit('REFUSED leak_check in --description')
            body = {'state': args.state, 'context': args.context, 'description': args.description[:140]}
            if args.target_url:
                body['target_url'] = args.target_url
            gh.post(f'/statuses/{args.sha}', body)
            _say(f'STATUS {args.context}={args.state} sha={args.sha[:12]}')
        elif args.cmd == 'check':
            body = {'name': args.name, 'head_sha': args.sha, 'output': {'title': args.title[:255]}}
            if args.in_progress:
                body.update(status='in_progress')
                body['output']['summary'] = 'Running.'
            else:
                if not args.conclusion or not args.summary_file:
                    sys.exit('check needs --conclusion and --summary-file (or --in-progress)')
                body.update(status='completed', conclusion=args.conclusion)
                body['output']['summary'] = _read_body(args.summary_file)[:65000]
            if args.details_url:
                body['details_url'] = args.details_url
            out = gh.post('/check-runs', body)
            _say(f"CHECK {args.name}={body.get('conclusion', 'in_progress')} sha={args.sha[:12]} url={out.get('html_url')}")
        elif args.cmd == 'review':
            body = {'commit_id': args.commit, 'event': args.event, 'body': _read_body(args.body_file)}
            out = gh.post(f'/pulls/{args.pr}/reviews', body)
            _say(f"REVIEW {args.event} pr={args.pr} sha={args.commit[:12]} id={out.get('id')} url={out.get('html_url')}")
        elif args.cmd == 'comment':
            out = gh.post(f'/issues/{args.pr}/comments', {'body': _read_body(args.body_file)})
            _say(f"COMMENT pr={args.pr} url={out.get('html_url')}")
        elif args.cmd == 'issue':
            body = _read_body(args.body_file)
            q = urllib.parse.quote(gh.bot_login)
            existing = [x for x in gh.get(f'/repos/{gh.owner}/{gh.name}/issues?state=open&creator={q}', paginate=True)
                        if x.get('title') == args.title and 'pull_request' not in x]
            if existing:
                out = gh.post(f"/issues/{existing[0]['number']}/comments", {'body': body})
                _say(f"ISSUE_COMMENT number={existing[0]['number']} url={out.get('html_url')}")
            else:
                out = gh.post('/issues', {'title': args.title, 'body': body})
                _say(f"ISSUE number={out['number']} url={out['html_url']}")
        elif args.cmd == 'get':
            print(json.dumps(gh.get(args.path, paginate=args.paginate), indent=2, ensure_ascii=False))
    except GitHubError as exc:
        hint = ''
        if exc.status in (401, 403):
            hint = '\nhint: check the App permissions in docs/github-app.md and that the App is installed on the repo'
        sys.exit(f'FAILED {args.cmd}: {exc}{hint}')


if __name__ == '__main__':
    main()
