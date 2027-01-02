"""Whether this shell sees an embedding provider for ChunkHound, by the places where ChunkHound 7.0.0 takes one from. A
program around `chunkhound` may give one that it does not see: the mark of an index run of the kit that ended well counts
too. Starts no ChunkHound and asks nothing of the web. Of a key, and of an address, which can have one in it, only
whether it is there is kept. No text is made of either, nor of the error of a file that cannot be read, which can quote
it. Library only."""
import json
import os
from pathlib import Path

from shared.chunkhound.index_clones import clones_with_chunkhound
from shared.chunkhound.index_state import is_marked_with_provider, printable

# In the home folder. Only the first that exists counts.
GLOBAL_SETTINGS_FILES = ('.config/chunkhound/chunkhound.json', '.config/chunkhound/.chunkhound.json',
                         '.chunkhound/chunkhound.json', '.chunkhound/.chunkhound.json', 'chunkhound.json',
                         '.chunkhound.json')
MAY_BE_GIVEN = ('(a program around `chunkhound` may give one, and `bin/devloop agent_tools index` shows whether it '
                'works)')
NO_PROVIDER = (f'this shell sees no embedding provider for ChunkHound {MAY_BE_GIVEN}: neither '
               'CHUNKHOUND_EMBEDDING__PROVIDER nor a settings file of ChunkHound names one')
NO_KEY = (f"this shell sees neither a key nor a base_url for ChunkHound's embedding provider {MAY_BE_GIVEN}: a key "
          'belongs in CHUNKHOUND_EMBEDDING__API_KEY or, for voyageai, in VOYAGE_API_KEY')
NO_VOYAGE_FORMAT = ("ChunkHound's embedding provider is voyageai, but its format for reranking is not voyage: that "
                    'belongs in CHUNKHOUND_EMBEDDING__RERANK_FORMAT, or in rerank_format of a settings file of '
                    'ChunkHound')
NO_RERANK_MODEL = ("ChunkHound's embedding provider is voyageai with an address for reranking, but without a model "
                   'for it, and ChunkHound refuses such settings: the model belongs in '
                   'CHUNKHOUND_EMBEDDING__RERANK_MODEL, or in rerank_model of a settings file of ChunkHound')
VOYAGE_FORMAT_REFUSED = ("ChunkHound's format for reranking is voyage, but its embedding provider is not voyageai, and "
                         'ChunkHound refuses such settings: another format belongs in '
                         'CHUNKHOUND_EMBEDDING__RERANK_FORMAT, or in rerank_format of a settings file of ChunkHound')
NO_COHERE_MODEL = ("ChunkHound's format for reranking is cohere, but without a model for it, and ChunkHound refuses "
                   'such settings: the model belongs in CHUNKHOUND_EMBEDDING__RERANK_MODEL, or in rerank_model of a '
                   'settings file of ChunkHound')
OTHER_ENVIRONMENT = '; the agents may have another environment than the shell of this check'


def embedding_provider_warnings(cfg):
    """Each once. It names the clones only when it does not hold for all of them. None while ChunkHound is off."""
    found = [clone for _, clone in clones_with_chunkhound(cfg)]
    clones = [clone for clone in found if clone] or found[:1]       # no role has a path: the other places still count
    clones_of = {}
    for clone in clones:
        for warning in missing_for(clone):
            clones_of.setdefault(warning, []).append(clone)
    return [printable(warning + ('' if named == clones else f" (in {', '.join(named)})") + OTHER_ENVIRONMENT)
            for warning, named in clones_of.items()]


def missing_for(clone):
    embedding = embedding_in_environment()
    for file in settings_files(clone):
        in_file = embedding_in_file(file)
        if in_file is None:
            return [f'{file} cannot be read as a settings file of ChunkHound']
        embedding |= in_file
    if not embedding['provider']:
        return [] if has_shown_provider(clone) else [NO_PROVIDER]
    is_voyage = embedding['provider'] == 'voyageai'
    has_key = embedding['api_key'] or (is_voyage and bool(os.environ.get('VOYAGE_API_KEY')))
    missing = []
    if not has_key and not embedding['base_url'] and not has_shown_provider(clone):
        missing.append(NO_KEY)
    if not is_voyage:
        return missing + refused_for_reranking_without_voyageai(embedding)
    if embedding['rerank_format'] != 'voyage':
        missing.append(NO_VOYAGE_FORMAT)
    if needs_rerank_model(embedding) and not has_rerank_model(embedding):
        missing.append(NO_RERANK_MODEL)
    return missing


def has_shown_provider(clone):
    """Not asked for '', where no role has a path: git would look in the folder of this command."""
    return clone != '' and is_marked_with_provider(clone)


def refused_for_reranking_without_voyageai(embedding):
    """ChunkHound asks this also without an address for reranking, and stops at the first that it refuses."""
    if embedding['rerank_format'] == 'voyage':
        return [VOYAGE_FORMAT_REFUSED]
    if embedding['rerank_format'] == 'cohere' and not has_rerank_model(embedding):
        return [NO_COHERE_MODEL]
    return []


def needs_rerank_model(embedding):
    return embedding['rerank_url'] and embedding['rerank_format'] in ('voyage', 'cohere')


def has_rerank_model(embedding):
    return bool(str(embedding['rerank_model'] or '').strip())


def embedding_in_environment():
    def variable(name):     # the second is its older form, which counts only while the first is not there at all
        return os.environ.get(f'CHUNKHOUND_EMBEDDING__{name}', os.environ.get(f'CHUNKHOUND_EMBEDDING_{name}'))
    return {'provider': variable('PROVIDER'), 'api_key': bool(variable('API_KEY')),
            'base_url': bool(variable('BASE_URL')),
            'rerank_format': os.environ.get('CHUNKHOUND_EMBEDDING__RERANK_FORMAT'),     # these three have no older form
            'rerank_url': bool(os.environ.get('CHUNKHOUND_EMBEDDING__RERANK_URL')),
            'rerank_model': os.environ.get('CHUNKHOUND_EMBEDDING__RERANK_MODEL')}


def settings_files(clone):
    """Those that count for this clone, in ChunkHound's order: a later one wins. A relative path counts from the clone,
    where ChunkHound is started."""
    files = [file for name in GLOBAL_SETTINGS_FILES if is_there_or_closed(file := Path.home() / name)][:1]
    if named := os.environ.get('CHUNKHOUND_GLOBAL_CONFIG_FILE'):
        files = [file for file in [Path(clone, named)] if is_there_or_closed(file)]
    if clone and is_there_or_closed(Path(clone, '.chunkhound.json')):
        files.append(Path(clone, '.chunkhound.json'))
    if named := os.environ.get('CHUNKHOUND_CONFIG_FILE'):
        files.append(Path(clone, named))        # also when it is not there: ChunkHound refuses to start then
    return files


def is_there_or_closed(file):
    """Not exists(), which takes a file in a folder that may not be entered for one that is not there. To read it fails
    then, and the warning about that names it."""
    try:
        file.stat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return True


def embedding_in_file(file):
    """Its object `embedding`, or None when the file cannot be read as such settings."""
    try:
        embedding = json.loads(file.read_text(encoding='utf-8-sig'), object_hook=without_values).get('embedding', {})
    except (OSError, ValueError, RecursionError, AttributeError):       # the last one: it is a list, for one
        return None
    return embedding if isinstance(embedding, dict) else None


def without_values(table):
    """Called for each object as soon as it is read: of a key and an address only whether it is there."""
    return table | {name: bool(table[name]) for name in ('api_key', 'base_url', 'rerank_url') if name in table}
