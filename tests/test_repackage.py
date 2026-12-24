"""paca-receiver/repackage.py against a release that is made up here and served on this machine: nothing in it is
from the plugin."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'paca-receiver'))
import repackage  # noqa: E402

HOST = 'receiver.example.com'
PLUGIN = b'{"id": "demo",  "about": "sends to *",\n "backend": {"allowedOutboundDomains": [ "*" ], "keys": ["*"]}}\n'
WASM, SQL, PAGE, *_ = repackage.FILES


def archive(**files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w:gz') as tar:
        for name, data in files.items():
            item = tarfile.TarInfo(name.replace('_', '.'))
            item.size, item.mtime, item.mode, item.uname = len(data), 1700000000, 0o640, 'someone'
            tar.addfile(item, io.BytesIO(data))
    return out.getvalue()


def content(data):
    """What an archive holds: of each file its name, bytes, time, mode and owner."""
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return [(m.name, tar.extractfile(m).read(), m.mtime, m.mode, m.uname) for m in tar]


class Release(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        name = self.path[1:]
        self.server.asked.append(name)
        data = self.server.files.get(name)
        self.send_response(404 if data is None else 302 if self.server.elsewhere else 200)
        if self.server.elsewhere:
            self.send_header('Location', self.server.elsewhere + name)
        self.send_header('Content-Length', str(len(data or b'')))
        self.end_headers()
        self.wfile.write(data or b'')


class RepackageTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.to = os.path.join(self.dir, 'copy')
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Release)
        self.server.asked, self.server.elsewhere = [], None
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.release(PLUGIN)

    def release(self, plugin):
        files = {WASM: b'code', SQL: b'tables', PAGE: b'page',
                 repackage.MANIFEST: archive(a_txt=b'{"allowedOutboundDomains": ["*"]}', plugin_json=plugin)}
        self.server.files = dict(files, **{'checksums.txt': ''.join(
            f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name, data in files.items()).encode()})

    def run_it(self, host=HOST, to=None):
        """What it printed, or the text of its error."""
        out = io.StringIO()
        with mock.patch.object(repackage, 'RELEASE', f'http://127.0.0.1:{self.server.server_address[1]}/'), \
                mock.patch.object(sys, 'argv', ['repackage.py', f'--host={host}', '--to', to or self.to]), \
                contextlib.redirect_stdout(out):
            try:
                repackage.main()
            except SystemExit as exc:
                return str(exc)
        return out.getvalue()

    def refused(self, *words, **args):
        """It ends with an error that holds the words, and there is no copy and nothing left of one."""
        before = os.listdir(self.dir)
        out = self.run_it(**args)
        self.assertRegex(out, '^(REFUSED|FAILED) ')
        for word in words:
            self.assertIn(word, out)
        self.assertEqual(os.listdir(self.dir), before)

    def test_only_the_host_differs_in_the_copy(self):
        for host in (HOST, '192.0.2.7'):
            self.assertIn(f'may reach {host}', self.run_it(host))
            copy = {}
            for name in os.listdir(self.to):
                with open(os.path.join(self.to, name), 'rb') as fh:
                    copy[name] = fh.read()
            self.assertEqual(set(copy), set(repackage.FILES))
            for name in (WASM, SQL, PAGE):
                self.assertEqual(copy[name], self.server.files[name])
            old, new = (content(files[repackage.MANIFEST]) for files in (self.server.files, copy))
            self.assertEqual(new[0], old[0])
            self.assertEqual(new[1], ('plugin.json', PLUGIN.replace(b'[ "*" ]', b'[ "%s" ]' % host.encode()), *old[1][2:]))
            self.assertEqual(json.loads(new[1][1])['backend'], {'allowedOutboundDomains': [host], 'keys': ['*']})
            self.assertEqual(os.listdir(self.dir), ['copy'])
            shutil.rmtree(self.to)

    def test_each_file_has_to_be_the_published_one(self):
        for name in repackage.FILES:
            for change, words in ((lambda: self.server.files.update({name: self.server.files[name] + b'x'}), 'checksum differs'),
                                  (lambda: self.server.files.pop(name), '404'),
                                  (lambda: self.server.files.update({'checksums.txt': self.server.files['checksums.txt'].replace(
                                      name.encode(), b'another')}), 'no checksum')):
                self.release(PLUGIN)
                change()
                self.refused(name, words)
        self.release(PLUGIN)
        del self.server.files['checksums.txt']
        self.refused('checksums.txt', '404')

    def test_the_host_is_one_name_or_address(self):
        for host in ('*', '', ' ', '*.example.com', 'https://' + HOST, HOST + ':9890', HOST + '/paca', 'a b', HOST + '.',
                     '.' + HOST, 'a..b', '-a.example', 'a_b', 'b\u00fccher.example', '192.0.2.256', '1.2.3', '::1',
                     f'{HOST},x', HOST + '\n', 'a' * 64, 'a.' * 127 + 'a', 'x"]'):
            self.refused('--host', host=host)
        self.assertEqual(self.server.asked, [])
        for host in ('receiver', 'xn--bcher-kva.example', '3com.example', '203.0.113.9'):
            self.assertTrue(repackage.is_host(host), host)

    def test_a_manifest_that_is_not_as_expected(self):
        for plugin in (PLUGIN.replace(b'[ "*" ]', b'["a.example"]'), PLUGIN.replace(b'[ "*" ]', b'["*", "a.example"]'),
                       PLUGIN + PLUGIN):
            self.release(plugin)
            self.refused('plugin.json')

    def test_where_it_writes(self):
        self.refused('in this repository', to=os.path.join(ROOT, 'work', 'plugin'))
        self.refused('in this repository', to=ROOT)
        link = os.path.join(self.dir, 'link')
        os.symlink(ROOT, link)
        self.refused('in this repository', to=os.path.join(link, 'plugin'))
        self.refused('cannot be written', to=os.path.join(self.dir, 'none', 'copy'))
        os.mkdir(self.to)
        self.refused('exists already')
        self.assertEqual(os.listdir(self.to), [])
        self.assertFalse(os.path.exists(os.path.join(ROOT, 'work', 'plugin')))

    def test_the_repository_in_another_spelling(self):
        link = os.path.join(self.dir, 'bin', 'repackage.py')
        os.mkdir(os.path.dirname(link))
        os.symlink(os.path.join(ROOT, 'paca-receiver', 'repackage.py'), link)
        res = subprocess.run([sys.executable, link, '--host', HOST, '--to', os.path.join(ROOT, 'work', 'plugin')], text=True,
                             capture_output=True, env=dict(os.environ, https_proxy='http://127.0.0.1:1'))   # never to GitHub
        self.assertIn('in this repository', res.stderr)
        other = ROOT.swapcase()
        if not os.path.exists(other):
            self.skipTest('names in another case are other names here')
        self.refused('in this repository', to=os.path.join(other, 'work', 'plugin'))

    def test_an_error_while_it_writes_leaves_nothing(self):
        with mock.patch.object(repackage.os, 'rename', side_effect=OSError('disk full')):
            self.refused('disk full')

    def test_it_follows_the_release_to_github_only(self):
        self.server.elsewhere = f'http://localhost:{self.server.server_address[1]}/'
        self.refused('sends to http://localhost')
        self.assertEqual(len(self.server.asked), 1)
        request = urllib.request.Request(repackage.RELEASE)
        for url in ('http://' + repackage.REDIRECT, f'https://{repackage.REDIRECT}.example.com', 'https://example.com',
                    f'https://{repackage.REDIRECT}@example.com', f'https://{repackage.REDIRECT}:8443'):
            with self.assertRaises(SystemExit, msg=url):
                repackage.OnlyGitHub().redirect_request(request, None, 302, 'Found', {}, url + '/x')
        there = f'https://{repackage.REDIRECT}/x'
        self.assertEqual(repackage.OnlyGitHub().redirect_request(request, None, 302, 'Found', {}, there).full_url, there)
        self.assertTrue(repackage.RELEASE.startswith('https://github.com/Paca-AI/paca-plugin-webhook/'))
        self.assertTrue(repackage.RELEASE.endswith('/v0.2.1/'))


if __name__ == '__main__':
    unittest.main()
