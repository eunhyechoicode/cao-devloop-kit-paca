#!/usr/bin/env python3
"""Prepares Paca's official webhook plugin so that it may send to this kit's receiver. A person runs it once.

  devloop repackage --host HOST --to FOLDER

It gets the files of the plugin's release VERSION, checks each one against the checksums that the release publishes,
and writes them to the new FOLDER. Only one entry differs there: in plugin.json the plugin may reach HOST instead of
every host (`*`). It installs nothing: docs/paca-webhook-plugin.md has the steps before and after it.

HOST is the name or IPv4 address in the webhook's URL, which the receiver's certificate names. FOLDER must not exist
yet, and not be in this repository. After an error there is no FOLDER.

The checksums come from the same release as the files. So they show a file that arrived damaged or incomplete, but
not a release that somebody replaced as a whole.

Read in the source of Paca v0.24.0, not tried: it checks no signature and no checksum when a plugin is installed, so
a changed plugin.json is as good as the published one. GitHub sends a release's files from REDIRECT.
"""
import argparse
import gzip
import hashlib
import http.client
import io
import ipaddress
import json
import os
import pathlib
import re
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request

from shared.connections import DOWNLOAD_TIMEOUT_SECONDS
from shared.kit_folder import KIT_FOLDER

VERSION = 'v0.2.1'
RELEASE = f'https://github.com/Paca-AI/paca-plugin-webhook/releases/download/{VERSION}/'
REDIRECT = 'release-assets.githubusercontent.com'
CHECKSUMS, MANIFEST = 'checksums.txt', 'webhook-plugin-manifest.tar.gz'
FILES = ('webhook-backend-wasm.tar.gz', 'webhook-frontend-dist.tar.gz', 'webhook-migrations.tar.gz', MANIFEST)


class OnlyGitHub(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlsplit(newurl)
        if (url.scheme, url.netloc) != ('https', REDIRECT):
            sys.exit(f'REFUSED the release sends to {url.scheme}://{url.hostname}, not to https://{REDIRECT}')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(name):
    try:
        with urllib.request.build_opener(OnlyGitHub).open(RELEASE + name, timeout=DOWNLOAD_TIMEOUT_SECONDS) as answer:
            return answer.read()
    except (OSError, http.client.HTTPException) as exc:
        if isinstance(exc, urllib.error.HTTPError):
            exc.close()   # left open, Python warns about it
        sys.exit(f'FAILED {name} of the release {VERSION} cannot be read: {exc}')


def is_host(text):
    try:
        return bool(ipaddress.IPv4Address(text))
    except ValueError:   # a name: its last part is no number, or it would be a wrong address
        part = r'[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
        return len(text) < 254 and bool(re.fullmatch(rf'({part}\.)*(?![0-9]+$){part}', text))


def prepare(files, checksums, host):
    """The copy, {name: bytes}, of the released `files`, {name: bytes}. `checksums` is the text of their list."""
    published = {name: value for value, _, name in (line.partition('  ') for line in checksums.splitlines())}
    for name in FILES:
        if name not in published:
            sys.exit(f'REFUSED the release publishes no checksum for {name}')
        if hashlib.sha256(files[name]).hexdigest() != published[name]:
            sys.exit(f'REFUSED {name} is not the published file: its checksum differs')
    return dict(files, **{MANIFEST: with_host(files[MANIFEST], host)})


def with_host(archive, host):
    """The archive again, with `host` instead of `*` in its plugin.json. Everything else stays byte for byte."""
    new_archive, hosts_replaced = io.BytesIO(), 0
    with tarfile.open(fileobj=io.BytesIO(archive)) as old, \
            gzip.GzipFile(fileobj=new_archive, mode='wb', mtime=0) as packed, \
            tarfile.open(fileobj=packed, mode='w') as new:
        for item in old:
            data = old.extractfile(item).read() if item.isfile() else b''
            if item.name == 'plugin.json':
                data, hosts_replaced = re.subn(rb'("allowedOutboundDomains"\s*:\s*\[\s*)"\*"(\s*\])',
                                               lambda m: m[1] + json.dumps(host).encode() + m[2], data)
                item.size = len(data)
            new.addfile(item, io.BytesIO(data))
    if hosts_replaced != 1:
        sys.exit(f'REFUSED plugin.json names its hosts in another way than {VERSION} does')
    return new_archive.getvalue()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--host', required=True)
    ap.add_argument('--to', required=True, metavar='FOLDER')
    args = ap.parse_args()
    to = os.path.realpath(args.to)
    if not is_host(args.host):
        sys.exit('REFUSED --host has to be one host name or IPv4 address, without https://, a port or *')
    # The same folder, not the same text: a file system may ignore the case of a name.
    if any(os.path.exists(p) and os.path.samefile(p, KIT_FOLDER) for p in (to, *pathlib.Path(to).parents)):
        sys.exit('REFUSED --to is in this repository, which holds nothing of the plugin')
    if os.path.exists(to):
        sys.exit(f'REFUSED {to} exists already')
    copy = prepare({name: fetch(name) for name in FILES}, fetch(CHECKSUMS).decode(), args.host)
    try:
        with tempfile.TemporaryDirectory(dir=os.path.dirname(to)) as beside:
            folder = os.path.join(beside, 'copy')
            os.mkdir(folder)
            for name, data in copy.items():
                with open(os.path.join(folder, name), 'wb') as fh:
                    fh.write(data)
            os.rename(folder, to)
    except OSError as exc:
        sys.exit(f'FAILED {to} cannot be written: {exc}')
    print(f'WRITTEN {to}: the plugin {VERSION}, which may reach {args.host}\nnext: docs/paca-webhook-plugin.md, step 3')
