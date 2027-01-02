#!/usr/bin/env python3
"""One place for this install's values: workplace.toml deep-merged with workplace.local.toml.

  devloop workplace show                 print the merged, non-secret values
  devloop workplace get <dotted.key>     print one value (JSON for objects)
  devloop workplace link <KEY>           print the address that opens a Story, draft or task in Paca
  devloop workplace check                report settings that are wrong, unfinished or from an
                                         older kit, and warn of a value that another team.name gives and when
                                         ChunkHound is switched on without an embedding provider; exit 1 on any
                                         ERROR
  devloop workplace render <tmpl> <out> --role <role>
                                         fill the blanks of a profile template, such as {{MODEL}}, for
                                         one team role
  devloop workplace policies             fill the policies of the kit's Paca roles with the ids of paca.accounts,
                                         into state/paca-policies (see setup/paca_policies/README.md)
  devloop workplace convert              bring the settings of an older kit over, between two Stories: write
                                         workplace.local.toml from its workplace.local.json, or give the agents the new
                                         names in it, in state/team.json and in state/clearing.json; the setting
                                         `profile` goes. The old file stays, with .old

load() in shared/settings.py is the one function that puts the two files together; every other script uses it.
Values are never secrets: the CAO token and the GitHub App key are referenced by env-var name
or file path only.
"""
import argparse
import json
import os
import sys

from commands.workplace_checks.embedding_provider import embedding_provider_warnings
from shared.cao.token import read_token_file
from shared.fill_templates import render, write_policies
from shared.kit_folder import KIT_FOLDER
from shared.paca.links import task_link
from shared.settings import board_on, dotted, load, public_view
from shared.settings_check import check_settings, errors_and_empty, old_file_warnings, require_valid
from shared.team.roles import TeamRole


def do_show(cfg):
    print(json.dumps(public_view(cfg), indent=2, ensure_ascii=False))


def token_file_errors(cfg):
    """Why the file with CAO's token would be refused, also when the environment has the token now."""
    path = dotted(cfg, 'cao.token_env_file')
    if not path or not isinstance(path, str):
        return []
    try:
        read_token_file(path)
    except OSError as exc:
        return [str(exc)]
    return []


def do_check(cfg):
    errors, warnings = check_settings(cfg, board_on(cfg))
    errors += token_file_errors(cfg)
    warnings += old_file_warnings(cfg)
    if not errors_and_empty(cfg, 'agent_tools', 'clones')[0]:   # an error there leaves open which role has ChunkHound
        warnings += embedding_provider_warnings(cfg)
    for line in errors:
        print(f'ERROR {line}')
    for line in warnings:
        print(f'WARN {line}')
    print(f'{"INVALID" if errors else "OK"} errors={len(errors)} warnings={len(warnings)}')
    sys.exit(1 if errors else 0)


def do_get(cfg, key):
    value = dotted(cfg, key)
    if value is None:
        sys.exit(f'no such key: {key}')
    print(json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value)


def do_link(cfg, key):
    print(task_link(cfg, key) or 'NO_LINK the board is off, or paca.web_url (or else paca.url) has no usable address')


def do_render(cfg, template, out, agent):
    require_valid(cfg, board_on(cfg))
    if agent not in TeamRole:
        sys.exit(f'unknown role {agent!r}; roles: {sorted(map(str, TeamRole))}')
    text = render(cfg, template, agent)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, 'w') as fh:
        fh.write(text)
    print(f'RENDERED {out}')


def do_policies(cfg):
    write_policies(cfg)


def do_convert():
    from setup.update.convert_settings import convert   # only here: the services start without setup/
    convert(os.environ.get('DEVLOOP_KIT') or str(KIT_FOLDER))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('show')
    sub.add_parser('check')
    g = sub.add_parser('get')
    g.add_argument('key')
    sub.add_parser('link').add_argument('key')
    r = sub.add_parser('render')
    r.add_argument('template')
    r.add_argument('out')
    r.add_argument('--role', required=True)
    sub.add_parser('policies')
    sub.add_parser('convert')
    args = ap.parse_args()
    if args.cmd == 'convert':       # before load(), which stops when there is only the old file
        return do_convert()
    cfg = load()
    if args.cmd == 'show':
        return do_show(cfg)
    if args.cmd == 'check':
        return do_check(cfg)
    if args.cmd == 'get':
        return do_get(cfg, args.key)
    if args.cmd == 'link':
        return do_link(cfg, args.key)
    if args.cmd == 'render':
        return do_render(cfg, args.template, args.out, args.role)
    if args.cmd == 'policies':
        return do_policies(cfg)
