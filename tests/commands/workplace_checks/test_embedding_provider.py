"""Which embedding provider ChunkHound would find, and what is missing. HOME and the environment are the test's own."""
import json
import os
from pathlib import Path
from unittest import mock

from commands.workplace_checks.embedding_provider import (GLOBAL_SETTINGS_FILES, NO_COHERE_MODEL, NO_KEY, NO_PROVIDER,
                                                          NO_RERANK_MODEL, NO_VOYAGE_FORMAT, OTHER_ENVIRONMENT,
                                                          VOYAGE_FORMAT_REFUSED, embedding_provider_warnings)
from shared.chunkhound.index_clones import index_clone
from tests.helpers.chunkhound import KEY, ChunkHoundCase

NEW, OLD = 'CHUNKHOUND_EMBEDDING__', 'CHUNKHOUND_EMBEDDING_'
OPENAI = {'provider': 'openai', 'api_key': KEY}
VOYAGE = {'provider': 'voyageai', 'api_key': KEY, 'rerank_format': 'voyage'}


class EmbeddingProviderTest(ChunkHoundCase):
    def setUp(self):
        super().setUp()
        self.home, self.one, self.two = (self.folder / name for name in ('home', 'one', 'two'))
        for folder in (self.home, self.one, self.two):
            folder.mkdir()
        self.enterContext(mock.patch.dict(os.environ, {'HOME': str(self.home)}, clear=True))
        self.has_chunkhound(DEVELOPER=self.one)

    def put(self, file, **embedding):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({'llm': {'api_key': KEY}, 'embedding': embedding}))

    def missing(self, **environment):
        """The warnings without the sentence that each of them has. None has the key, and each can be printed."""
        with mock.patch.dict(os.environ, environment):
            warnings = embedding_provider_warnings(self.cfg)
        self.assertNotIn(KEY.encode(), '\n'.join(warnings).encode())
        for warning in warnings:
            self.assertTrue(warning.endswith(OTHER_ENVIRONMENT), warning)
        return [warning.removesuffix(OTHER_ENVIRONMENT) for warning in warnings]

    def test_what_is_missing_in_the_environment(self):
        openai, voyage = {f'{NEW}PROVIDER': 'openai'}, {f'{NEW}PROVIDER': 'voyageai'}
        key, with_format = {f'{NEW}API_KEY': KEY}, {f'{NEW}RERANK_FORMAT': 'voyage'}
        for environment, missing in (
                ({}, [NO_PROVIDER]), (key, [NO_PROVIDER]), (openai, [NO_KEY]), (openai | key, []),
                (openai | {f'{NEW}BASE_URL': f'http://x:{KEY}@127.0.0.1'}, []),
                (openai | {'VOYAGE_API_KEY': KEY}, [NO_KEY]),
                ({f'{OLD}PROVIDER': 'openai', f'{OLD}API_KEY': KEY}, []),
                ({f'{OLD}PROVIDER': 'openai', f'{OLD}BASE_URL': 'http://127.0.0.1'}, []),
                (openai | {f'{NEW}API_KEY': '', f'{OLD}API_KEY': KEY}, [NO_KEY]),   # the older form is not asked then
                (voyage, [NO_KEY, NO_VOYAGE_FORMAT]), (voyage | key, [NO_VOYAGE_FORMAT]),
                (voyage | key | {f'{NEW}RERANK_FORMAT': 'auto'}, [NO_VOYAGE_FORMAT]), (voyage | with_format, [NO_KEY]),
                (voyage | key | with_format, []), (voyage | {'VOYAGE_API_KEY': KEY} | with_format, [])):
            with self.subTest(environment):
                self.assertEqual(self.missing(**environment), missing)

    def test_an_index_run_that_ended_well_shows_a_provider_until_chunkhound_fails(self):
        clone = self.make_clone('indexed')
        settings = clone / '.chunkhound.json'
        self.has_chunkhound(DEVELOPER=clone)
        openai, voyage = {f'{NEW}PROVIDER': 'openai'}, {f'{NEW}PROVIDER': 'voyageai'}
        cohere = openai | {f'{NEW}RERANK_FORMAT': 'cohere'}
        self.enterContext(mock.patch.dict(os.environ, {'PATH': str(self.program.parent)}))   # the check could start it
        advice = 'program around `chunkhound` may give one, and `bin/devloop agent_tools index` shows whether it works'
        self.assertRegex(self.missing()[0], f'^this shell sees no embedding provider .*{advice}')
        self.assertRegex(self.missing(**openai)[0], f'^this shell sees neither a key nor a base_url .*{advice}')
        for status, line, no_provider, no_key in ((None, '', [NO_PROVIDER], [NO_KEY]), (0, 'INDEXED', [], []),
                                                  (3, 'INDEX_HAS_GAPS', [NO_PROVIDER], [NO_KEY])):
            with self.subTest(status=status):
                if status is not None:
                    self.other_chunkhound(status=status)
                    self.assertEqual(index_clone(self.cfg, str(clone), force_reindex=False).split()[0], line)
                    settings.unlink()       # the stand-in leaves an empty one
                    self.given_to_chunkhound()
                self.assertEqual(self.missing(), no_provider)
                self.assertEqual(self.missing(**openai), no_key)
                self.assertEqual(self.missing(**cohere), [*no_key, NO_COHERE_MODEL])
                self.assertEqual(self.missing(**voyage), [*no_key, NO_VOYAGE_FORMAT])
                settings.write_text('oops')
                self.assertEqual(self.missing(), [f'{settings} cannot be read as a settings file of ChunkHound'])
                settings.unlink()
                self.assertEqual(self.given_to_chunkhound(), [])        # the check starts none

    def test_an_address_for_reranking_needs_a_model_in_the_formats_voyage_and_cohere(self):
        address, model = {f'{NEW}RERANK_URL': f'https://x:{KEY}@example.com'}, {f'{NEW}RERANK_MODEL': 'rerank-a'}
        def settings(rerank_format, provider='voyageai'):
            return {f'{NEW}PROVIDER': provider, f'{NEW}API_KEY': KEY, f'{NEW}RERANK_FORMAT': rerank_format}
        for environment, missing in (
                (settings('voyage') | address, [NO_RERANK_MODEL]), (settings('voyage') | address | model, []),
                (settings('voyage') | address | {f'{NEW}RERANK_MODEL': ' '}, [NO_RERANK_MODEL]),
                (settings('voyage') | address | {f'{OLD}RERANK_MODEL': 'rerank-a'}, [NO_RERANK_MODEL]),
                (settings('voyage') | {f'{OLD}RERANK_URL': 'https://example.com'}, []),
                (settings('voyage') | {f'{NEW}RERANK_URL': ''}, []), (settings('voyage'), []),
                (settings('cohere') | address, [NO_VOYAGE_FORMAT, NO_RERANK_MODEL]),
                (settings('cohere'), [NO_VOYAGE_FORMAT]), (settings('tei') | address, [NO_VOYAGE_FORMAT]),
                (settings('cohere', provider='openai') | address, [NO_COHERE_MODEL])):
            with self.subTest(environment):
                self.assertEqual(self.missing(**environment), missing)

    def test_another_provider_than_voyageai_needs_a_model_in_the_format_cohere_and_never_has_the_format_voyage(self):
        address, model = {f'{NEW}RERANK_URL': 'https://example.com'}, {f'{NEW}RERANK_MODEL': 'rerank-a'}
        for rerank_format, others, missing in (
                ('cohere', {}, [NO_COHERE_MODEL]), ('cohere', {f'{NEW}RERANK_MODEL': ' '}, [NO_COHERE_MODEL]),
                ('cohere', model, []), ('voyage', {}, [VOYAGE_FORMAT_REFUSED]),
                ('voyage', address | model, [VOYAGE_FORMAT_REFUSED]), ('tei', address, []), ('auto', address, [])):
            with self.subTest(rerank_format, others=others):
                self.assertEqual(self.missing(**{f'{NEW}PROVIDER': 'openai', f'{NEW}API_KEY': KEY,
                                                 f'{NEW}RERANK_FORMAT': rerank_format}, **others), missing)

    def test_the_address_and_the_model_for_reranking_are_taken_from_the_last_place(self):
        file, model = self.one / '.chunkhound.json', {f'{NEW}RERANK_MODEL': 'rerank-a'}
        self.put(file, **VOYAGE, rerank_url=f'https://x:{KEY}@example.com')
        self.assertEqual((self.missing(), self.missing(**model)), ([NO_RERANK_MODEL], []))
        self.put(file, **VOYAGE, rerank_url='https://example.com', rerank_model=' ')
        self.assertEqual(self.missing(**model), [NO_RERANK_MODEL])
        self.put(file, **VOYAGE, rerank_url=None)
        self.assertEqual(self.missing(**{f'{NEW}RERANK_URL': 'https://example.com'}), [])

    def test_a_later_place_wins_value_by_value(self):
        last = self.folder / 'last.json'
        environment = {f'{NEW}PROVIDER': 'voyageai', f'{NEW}API_KEY': KEY, 'CHUNKHOUND_CONFIG_FILE': str(last)}
        self.put(last)
        self.assertEqual(self.missing(**environment), [NO_VOYAGE_FORMAT])
        self.put(self.home / 'chunkhound.json', rerank_format='voyage')
        self.assertEqual(self.missing(**environment), [])
        self.put(self.one / '.chunkhound.json', provider='voyageai', rerank_format='auto')
        self.assertEqual(self.missing(**environment), [NO_VOYAGE_FORMAT])
        self.put(last, provider='openai')
        self.assertEqual(self.missing(**environment), [])
        self.put(last, provider='openai', api_key=None)
        self.assertEqual(self.missing(**environment), [NO_KEY])

    def test_each_place_alone_is_enough(self):
        for file, environment in (
                *((self.home / name, {}) for name in GLOBAL_SETTINGS_FILES), (self.one / '.chunkhound.json', {}),
                (self.folder / 'global.json', {'CHUNKHOUND_GLOBAL_CONFIG_FILE': str(self.folder / 'global.json')}),
                (self.one / 'set' / 'last.json', {'CHUNKHOUND_CONFIG_FILE': 'set/last.json'})):
            with self.subTest(file):
                self.assertEqual(self.missing(**environment | {'CHUNKHOUND_CONFIG_FILE': ''}), [NO_PROVIDER])
                self.put(file, **VOYAGE)
                self.assertEqual(self.missing(**environment), [])
                file.unlink()

    def test_only_one_global_file_counts(self):
        for name in reversed(GLOBAL_SETTINGS_FILES):
            self.put(self.home / name)      # it hides those behind it, which name a provider
            self.assertEqual(self.missing(), [NO_PROVIDER])
            self.put(self.home / name, **OPENAI)
            self.assertEqual(self.missing(), [])
        self.assertEqual(self.missing(CHUNKHOUND_GLOBAL_CONFIG_FILE='/none'), [NO_PROVIDER])

    def test_a_file_that_cannot_be_read_is_one_warning_and_none_of_its_text(self):
        file = self.one / '.chunkhound.json'
        unreadable = [f'{file} cannot be read as a settings file of ChunkHound']
        for text in (f'{{"embedding": {{"api_key": "{KEY}" oops', f'["{KEY}"]', f'{{"embedding": "{KEY}"}}', '',
                     '[' * 100000, f'"{KEY}\udcff"'):
            with self.subTest(text[:60]):
                file.write_text(text, errors='surrogateescape')
                self.assertEqual(self.missing(), unreadable)
        file.unlink()
        file.mkdir()
        self.assertEqual(self.missing(), unreadable)
        file.rmdir()
        self.assertEqual(self.missing(CHUNKHOUND_CONFIG_FILE='/none'),
                         ['/none cannot be read as a settings file of ChunkHound'])

    def test_a_file_in_a_folder_that_may_not_be_entered_does_not_count_as_absent(self):
        """The refusal is a stand-in, as root may enter every folder."""
        self.put(self.home / GLOBAL_SETTINGS_FILES[-1], **OPENAI)       # nothing is missing but for the closed folder
        stat, named = Path.stat, self.folder / 'set' / 'global.json'
        for file, environment in ((self.home / GLOBAL_SETTINGS_FILES[0], {}), (self.one / '.chunkhound.json', {}),
                                  (named, {'CHUNKHOUND_GLOBAL_CONFIG_FILE': str(named)})):
            def refuse_in_its_folder(path, closed=file.parent, **how):
                if path.parent == closed:
                    raise PermissionError
                return stat(path, **how)
            with self.subTest(file), mock.patch.object(Path, 'stat', refuse_in_its_folder):
                self.assertEqual(self.missing(**environment),
                                 [f'{file} cannot be read as a settings file of ChunkHound'])

    def test_a_warning_for_several_clones_appears_once_and_names_them_only_when_they_differ(self):
        self.has_chunkhound(CONDUCTOR=self.one, DEVELOPER=self.two, REVIEWER=f'{self.two}/', FILTER='')
        self.assertEqual(self.missing(), [NO_PROVIDER])
        self.put(self.one / '.chunkhound.json', **OPENAI)
        self.assertEqual(self.missing(), [f'{NO_PROVIDER} (in {self.two})'])
        self.put(self.one / '.chunkhound.json', provider='openai')
        self.assertEqual(self.missing(), [f'{NO_KEY} (in {self.one})', f'{NO_PROVIDER} (in {self.two})'])
        self.has_chunkhound(DEVELOPER=self.folder / os.fsdecode(b'x\xff'), REVIEWER=self.two, FILTER=self.one)
        self.assertEqual(self.missing()[0], f'{NO_PROVIDER} (in {self.folder}/x\\xff, {self.two})')

    def test_without_the_path_of_a_clone_the_other_places_count(self):
        self.has_chunkhound(DEVELOPER='', REVIEWER='')
        self.assertEqual(self.missing(), [NO_PROVIDER])
        self.put(self.home / 'chunkhound.json', **OPENAI)
        self.assertEqual(self.missing(), [])

    def test_switched_off_nothing_is_said_and_no_file_is_read(self):
        self.put(self.one / '.chunkhound.json', provider='openai')
        tools = self.cfg['agent_tools']
        with mock.patch.object(Path, 'read_text', side_effect=AssertionError('a file was read')):
            for table, name, off in ((tools, 'enabled', False), (tools['chunkhound'], 'enabled', False),
                                     (tools['chunkhound'], 'roles', [])):
                with self.subTest(name), mock.patch.dict(table, {name: off}):
                    self.assertEqual(self.missing(), [])
            self.assertRaises(AssertionError, self.missing)
