#!/usr/bin/env python3
"""Lists everything in which a Paca project, the settings and the receiver's files do not fit. It only reads.

  check.py     a line for each thing, then how many; exit status 1 if there is one, else 0

The first word of a line says where to look:
  SETTINGS                the form of `paca` and `paca_receiver`, as bin/workplace.py checks them
  FILE                    the receiver's certificate, key or one of its secret files, with which it would not start
  PACA                    Paca, or a part of the project, cannot be read: nothing is known about that part
  VERSION PREFIX          Paca's release, the project's task prefix
  STATUSES TYPES MEMBERS  a name or a role in the settings that the project does not have; MEMBERS also when the
                          Analyst, paca.accounts.analyst, is no agent of the project or has not just the role Analyst

While that setting is empty nothing is said of an Analyst, and never of another agent in the project. A role is known
by its name only: not what it allows, nor whether the agent has one in the workspace too.
An empty setting has only its SETTINGS line. No line repeats a setting's value: it could be a key in the wrong
place. The settings name no custom field of Paca, so none is compared.

Assumed, because the trial did not show it: how Paca tells its version, and a member's roles and account (15 and 16 in
bin/paca_api.py).
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'bin'))
from paca_api import Paca, PacaError, wrong_roles  # noqa: E402
from request_handler import tls_context  # noqa: E402
from signed_request import read_secret  # noqa: E402
from workplace import PACA_NAMES, PACA_VERSION, dotted, load, paca_problems, receiver_problems  # noqa: E402


def texts(cfg, path):
    """The settings under `path` that are a text and not empty. The others are for the settings check to report."""
    group = dotted(cfg, path)
    return {k: v for k, v in group.items() if v and isinstance(v, str)} if isinstance(group, dict) else {}


def reason(exc, path):
    """Why the file at `path` is of no use, without the path: a secret in the wrong place may look like one."""
    text = getattr(exc, 'strerror', None) or str(exc)   # the text of an OSError has the path in another spelling
    return text.replace(path, 'the file') if path else text


def files(receiver):
    lines, pair = [], []
    for name in [name for name in ('cert_file', 'key_file', 'secret_file', 'start_secret_file') if name in receiver]:
        try:
            if name.endswith('secret_file'):
                read_secret(receiver, name)
            else:
                with open(receiver[name], 'rb') as fh:
                    if not fh.read().strip():
                        raise OSError(f'{receiver[name]} is empty')
                pair.append(name)
        except (OSError, PacaError) as exc:
            lines.append(f"FILE paca_receiver.{name}: {reason(exc, receiver[name])}")
    if len(pair) == 2:
        try:
            tls_context(receiver)
        except OSError as exc:
            lines.append(f'FILE {exc}')
    return lines


def ask(cfg):
    """({part: what Paca has}, the lines for what it does not tell). A 403 or 404 is about one part; after any other
    error nothing more is asked."""
    paca, found, lines = texts(cfg, 'paca'), {}, []
    where = {name: paca.get(name, '') for name in ('url', 'project_id', 'key_file')}
    try:
        if paca_problems({'paca': where})[0]:
            raise PacaError(0, 'the settings for its address, project or key file are wrong')
        client = Paca({'paca': dict(where, task_prefix='not used here')})
        for part in ('version', 'prefix', *PACA_NAMES):
            try:
                found[part] = getattr(client, part)()
            except PacaError as exc:
                if exc.status not in (403, 404):
                    raise
                lines.append(f'PACA the {part} cannot be read: {exc}')
    except PacaError as exc:
        what = 'refuses the key' if exc.status == 401 else 'cannot be read'
        lines.append(f"PACA {what}, so nothing more is compared: {reason(exc, where['key_file'])}")
    return found, lines


def wrong_analyst(account, members):
    """A line when `account`, paca.accounts.analyst, is no agent among `members` or has not just the role Analyst."""
    member = next((m for m in members if m['account'] == account), None)
    if not member or member['kind'] != 'agent':
        return ['paca.accounts.analyst has to be the account of an agent in the project; it is '
                + (f"of the kind {member['kind']}" if member else 'no member of it')]
    if member['roles'] != ['Analyst']:
        return ["paca.accounts.analyst has to have Paca's role Analyst and no other; it has: "
                f"{', '.join(member['roles']) or 'none'}. On the Team page give it that one, take the others away"]
    return []


def compare(cfg, found):
    """A line for each thing that Paca has otherwise than the settings. `found` is as ask() gives it."""
    lines, prefix = [], texts(cfg, 'paca').get('task_prefix')
    if found.get('version', PACA_VERSION) != PACA_VERSION:
        lines.append(f"VERSION this Paca is {found['version']!r}, the supported release is {PACA_VERSION}")
    if prefix and found.get('prefix', prefix) != prefix:
        lines.append(f"PREFIX paca.task_prefix is another than the project's, {found['prefix']!r}")
    for group in [name for name in PACA_NAMES if name in found]:
        wanted = texts(cfg, f'paca.{group}')
        if group == 'members':
            analyst = texts(cfg, 'paca.accounts').get('analyst')
            lines += [f'MEMBERS {line}' for line in wrong_roles(wanted, found[group])
                      + (wrong_analyst(analyst, found[group]) if analyst else [])]
            continue
        names = [x['name'] for x in found[group]]
        lines += [f"{group.upper()} paca.{group}.{key}: the project has {names.count(name) or 'none'} of this name; "
                  f"it has: {', '.join(names)}" for key, name in wanted.items() if names.count(name) != 1]
    return lines


def check(cfg):
    settings = [f'SETTINGS {line}' for found in (paca_problems(cfg), receiver_problems(cfg)) for line in sum(found, [])]
    found, unread = ask(cfg)
    return settings + files(texts(cfg, 'paca_receiver')) + unread + compare(cfg, found)


def main():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    lines = check(load())
    for line in lines:
        print(' '.join(line.split()))   # an answer that is quoted may have several lines
    print(f'FOUND {len(lines)}' if lines else 'OK nothing found: the settings, the project and the files fit')
    sys.exit(1 if lines else 0)


if __name__ == '__main__':
    main()
