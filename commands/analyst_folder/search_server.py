"""The Analyst's search as an MCP server over stdio, one JSON object a line, with one tool that only reads."""
import json
import sys

from commands.analyst_folder.project_settings import SEARCH_SERVER, SEARCH_TOOL
from commands.analyst_folder.search_clone import NoSearch, search_clone

TOOL = {
    'name': SEARCH_TOOL,
    'description': 'Finds places in the code in clone/ by what the code does, such as "retry a failed job". The answer '
                   'is a short list, each place with its path in clone/, its lines and the first of them. A place is '
                   'a hint: read the file before you rely on it. For an exact name use your own search.',
    'inputSchema': {'type': 'object', 'additionalProperties': False, 'required': ['query'],
                    'properties': {'query': {'type': 'string', 'description': 'What the code does, in a few words'}}},
    'annotations': {'readOnlyHint': True}}


def serve_search(folder):
    for line in sys.stdin.buffer:
        message = json.loads(line)
        if 'id' in message:         # a notice gets no answer
            print(json.dumps({'jsonrpc': '2.0', 'id': message['id'], **reply(message, folder)}), flush=True)


def reply(asked, folder):
    """The result or the error for one request of the CLI."""
    method, params = asked['method'], asked.get('params') or {}
    if method == 'initialize':      # what is used here is the same in every version of MCP
        return {'result': {'protocolVersion': params['protocolVersion'], 'capabilities': {'tools': {}},
                           'serverInfo': {'name': SEARCH_SERVER, 'version': '1'}}}
    if method == 'ping':
        return {'result': {}}
    if method == 'tools/list':
        return {'result': {'tools': [TOOL]}}
    if method == 'tools/call' and params['name'] == TOOL['name']:
        return {'result': call_tool(params.get('arguments'), folder)}
    return {'error': {'code': -32601, 'message': f'this server has only the tool {SEARCH_TOOL}'}}


def call_tool(arguments, folder):
    query = arguments.get('query') if isinstance(arguments, dict) and set(arguments) == {'query'} else None
    try:
        if not isinstance(query, str):
            raise NoSearch('Nothing was searched: the tool takes the text to search for, as query, and nothing else.')
        text, failed = search_clone(folder, query), False
    except NoSearch as exc:
        text, failed = str(exc), True
    return {'content': [{'type': 'text', 'text': text}], 'isError': failed}
