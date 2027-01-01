"""Stands in for AgentsView, which no test starts: a program on a PATH of the test's own. It does not show what the real
one does with its arguments and variables."""
import json
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from shared.team.roles import Provider

# It writes down its arguments and the variables that are named here, does what the test says, and answers: with an exit
# status and a text for the first two of its arguments. By its `daemon status` a sync starts a server.
OTHER_AGENTSVIEW = '''import fcntl, json, os, sys, time
with open({given!r}, 'a') as file:
    print(json.dumps([sys.argv[1:], {{name: os.environ.get(name) for name in {names}}}]), file=file)
command = ' '.join(sys.argv[1:3])
with open({given!r}) as file:
    if command == 'daemon status' and '"source", "sync"' in file.read(): command = 'status after sync'
{then}
status, printed = {answers}[command]
print({errors!r}, file=sys.stderr)
print(printed, end='')
sys.exit(status)
'''
NO_SERVER = 'No agentsview daemon is running.\n'
A_SERVER = 'agentsview running at http://127.0.0.1:8080\n'


class AgentsViewCase(unittest.TestCase):
    ERRORS = 'words of AgentsView'      # on its standard error, each time
    LEADS_ELSEWHERE = dict.fromkeys((
        'AGENTSVIEW_DATA_DIR', 'AGENTSVIEW_HOST', 'AGENTSVIEW_SERVER_TOKEN', 'AGENTSVIEW_PG_URL', 'AGENTSVIEW_MODE',
        'CLAUDE_CONFIG_DIR', 'CODEX_HOME', 'HTTP_PROXY'), '/elsewhere')
    GIVEN_BY_THE_KIT = ('HOME', 'CLAUDE_PROJECTS_DIR', 'CODEX_SESSIONS_DIR', 'AGENTSVIEW_DAEMON_IDLE_TIMEOUT',
                        'AGENTSVIEW_DISABLE_UPDATE_CHECK', 'AGENTSVIEW_TELEMETRY_ENABLED', 'AGENTSVIEW_NO_DAEMON')

    def setUp(self):
        self.home = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.home)
        self.given, self.program = self.home / 'given', self.home / 'bin' / 'agentsview'
        self.program.parent.mkdir()
        self.cfg = {'conversation_folders': {Provider.CLAUDE_CODE: '/its/claude', Provider.CODEX: '/its/codex'}}
        self.other_agentsview()
        for patch in (mock.patch.dict(os.environ, self.LEADS_ELSEWHERE | {
                          'PATH': str(self.program.parent), 'HOME': '/elsewhere', 'AGENTSVIEW_NO_DAEMON': '0'}),
                      mock.patch('pwd.getpwuid', return_value=SimpleNamespace(pw_dir=str(self.home)))):
            patch.start()
            self.addCleanup(patch.stop)

    def other_agentsview(self, then='', **answers):
        """`then` is Python code. An answer has the name of its command, with `_` for the space."""
        answers = {'daemon_status': (0, NO_SERVER), 'status_after_sync': (0, A_SERVER),
                   'source_sync': (0, 'Synced 3 sessions (2 failed)\n'),
                   'session_search': (0, '{"matches": []}\n'), 'session_list': (0, '{"sessions": []}\n'),
                   'session_get': (0, '{"id": "s1"}\n'), 'session_messages': (0, '{"messages": []}\n')} | answers
        code = self.home / 'stand_in.py'
        code.write_text(OTHER_AGENTSVIEW.format(
            given=str(self.given), names=[*self.GIVEN_BY_THE_KIT, *self.LEADS_ELSEWHERE], then=then, errors=self.ERRORS,
            answers={name.replace('_', ' '): answer for name, answer in answers.items()}))
        python = shlex.join([sys.executable, '-I', str(code)])      # its path may have a space, which `#!` cannot have
        self.program.write_text(f'#!/bin/sh\nexec {python} "$@"\n')
        self.program.chmod(0o755)

    def given_to_agentsview(self):
        """For each start: [arguments, variables]. The next call gives only what comes after."""
        if not self.given.exists():
            return []
        lines = self.given.read_text().splitlines()
        self.given.unlink()
        return [json.loads(line) for line in lines]
