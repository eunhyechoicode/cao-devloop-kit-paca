"""A client for GitHub as the kit's GitHub App (the bot), not as the repository owner. Library only.

The App's JWT is signed with the `openssl` CLI. The installation token is cached in state/gh-app-token.json (mode 0600)
and never printed. What a caller posts is sent as it is: the leak check is in commands/gh_app.py.
"""
import base64
import calendar
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

from shared.settings import error_line, wrong_settings

API = 'https://api.github.com'
UA = 'cao-devloop-kit'
REQUEST_TIMEOUT_SECONDS = 30
TOKEN_LEFT_SECONDS = 300     # a kept token that ends sooner is not used any more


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
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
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


# The settings that the App cannot do without. Another wrong one does not stop it: the merge gate must be able to turn
# auto-merge off then.
NEEDED = (('repo',), ('github_app',), ('github_app', 'app_id'), ('github_app', 'private_key_path'))


class GitHubApp:
    def __init__(self, cfg):
        self.cfg = cfg
        for path, what in wrong_settings(cfg, cfg):
            if path in NEEDED:
                sys.exit(f'configuration_error: {error_line(cfg, path, what)}')
        app = cfg.get('github_app', {})
        self.app_id = str(app.get('app_id') or '')
        self.key = app.get('private_key_path') or ''
        self.owner, self.name = cfg['repo'].split('/')
        self.cache_path = os.path.join(cfg['state_dir'], 'gh-app-token.json')
        if not self.app_id or not self.key:
            sys.exit('configuration_error: github_app.app_id and github_app.private_key_path must be set '
                     'in workplace.local.toml\nhint: see docs/github-app.md')
        if not os.path.exists(self.key):
            sys.exit('configuration_error: github_app.private_key_path does not exist')

    # Auth -----------------------------------------------------------------------------
    def _jwt(self):
        now = int(time.time())       # GitHub takes a token of ten minutes at most: 60 back, 540 ahead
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
            left = data.get('expires_epoch', 0) - time.time()
            if data.get('repo') == f'{self.owner}/{self.name}' and left > TOKEN_LEFT_SECONDS:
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
