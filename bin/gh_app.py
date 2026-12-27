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
import base64
import calendar
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from workplace import load, repo_parts  # noqa: E402
from leak_check import scan_text  # noqa: E402

API = 'https://api.github.com'
UA = 'cao-devloop-kit'


class GitHubError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(f'github {status}: {message}')
        self.status = status
        self.message = message


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


def _request(method, url, token, body=None, accept='application/vnd.github+json', scheme='Bearer'):
    headers = {'Accept': accept, 'User-Agent': UA, 'X-GitHub-Api-Version': '2022-11-28'}
    if token:
        headers['Authorization'] = f'{scheme} {token}'
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return (json.loads(raw) if raw else None), resp.headers
    except urllib.error.HTTPError as exc:
        text = exc.read().decode(errors='replace')
        try:
            message = json.loads(text).get('message', text[:200])
        except ValueError:
            message = text[:200]
        raise GitHubError(exc.code, message) from None
    except urllib.error.URLError as exc:
        raise GitHubError(0, str(exc.reason)) from None


class GitHubApp:
    def __init__(self, cfg):
        self.cfg = cfg
        app = cfg.get('github_app', {})
        self.app_id = str(app.get('app_id') or '')
        self.key = app.get('private_key_path') or ''
        self.owner, self.name = repo_parts(cfg)
        self.cache_path = os.path.join(cfg['state_dir'], 'gh-app-token.json')
        if not self.app_id or not self.key:
            sys.exit('configuration_error: github_app.app_id and github_app.private_key_path must be set '
                     'in workplace.local.json\nhint: see docs/github-app.md')
        if not os.path.exists(self.key):
            sys.exit('configuration_error: github_app.private_key_path does not exist')

    # Auth -----------------------------------------------------------------------------
    def _jwt(self):
        now = int(time.time())
        head = _b64(json.dumps({'alg': 'RS256', 'typ': 'JWT'}).encode())
        claim = _b64(json.dumps({'iat': now - 60, 'exp': now + 540, 'iss': self.app_id}).encode())
        signing = f'{head}.{claim}'.encode()
        sig = subprocess.run(['openssl', 'dgst', '-sha256', '-sign', self.key], input=signing,
                             capture_output=True, check=True).stdout
        return f'{head}.{claim}.{_b64(sig)}'

    def _load_cache(self):
        try:
            with open(self.cache_path) as fh:
                data = json.load(fh)
            if data.get('repo') == f'{self.owner}/{self.name}' and data.get('expires_epoch', 0) - time.time() > 300:
                return data
        except (OSError, ValueError):
            pass
        return None

    def _save_cache(self, data):
        os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
        tmp = self.cache_path + '.tmp'
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as fh:
            json.dump(data, fh)
        os.replace(tmp, self.cache_path)

    def session(self):
        cached = self._load_cache()
        if cached:
            return cached
        jwt = self._jwt()
        app, _ = _request('GET', f'{API}/app', jwt)
        inst, _ = _request('GET', f'{API}/repos/{self.owner}/{self.name}/installation', jwt)
        tok, _ = _request('POST', f"{API}/app/installations/{inst['id']}/access_tokens", jwt, body={})
        expires = tok['expires_at']
        epoch = calendar.timegm(time.strptime(expires, '%Y-%m-%dT%H:%M:%SZ'))
        data = {
            'repo': f'{self.owner}/{self.name}', 'token': tok['token'], 'expires_epoch': epoch,
            'expires_at': expires, 'installation_id': inst['id'], 'slug': app['slug'],
            'bot_login': f"{app['slug']}[bot]", 'permissions': tok.get('permissions', {}),
        }
        self._save_cache(data)
        return data

    @property
    def token(self):
        return self.session()['token']

    @property
    def bot_login(self):
        return self.session()['bot_login']

    # Calls ----------------------------------------------------------------------------
    def repo_url(self, path=''):
        return f'{API}/repos/{self.owner}/{self.name}{path}'

    def get(self, path, paginate=False):
        url = path if path.startswith('http') else (API + path if path.startswith('/') else self.repo_url('/' + path))
        if not paginate:
            return _request('GET', url, self.token)[0]
        items = []
        while url:
            page, headers = _request('GET', url + ('' if 'per_page=' in url else ('&' if '?' in url else '?') + 'per_page=100'), self.token)
            items.extend(page if isinstance(page, list) else [page])
            url = None
            for part in (headers.get('Link') or '').split(','):
                if 'rel="next"' in part:
                    url = part[part.find('<') + 1:part.find('>')]
        return items

    def post(self, path, body):
        return _request('POST', self.repo_url(path), self.token, body=body)[0]

    def graphql(self, query, variables=None):
        data, _ = _request('POST', f'{API}/graphql', self.token, body={'query': query, 'variables': variables or {}})
        if data.get('errors'):
            raise GitHubError(200, '; '.join(e.get('message', '?') for e in data['errors']))
        return data['data']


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
