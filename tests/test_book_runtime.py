"""Versioned retrieval/source contracts, with authored files and CPU stubs only."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / 'src'))
ARTIFACTS = Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS') or BACKEND / '.test-artifacts/book-runtime')


def pdf_bytes(label):
    """Small valid one-page PDF; no original textbook or rendering dependency."""
    stream = ('BT /F1 12 Tf 30 80 Td (' + label + ') Tj ET').encode('ascii')
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 120] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
        b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream']
    result = b'%PDF-1.4\n'; offsets = [0]
    for n, content in enumerate(objects, 1):
        offsets.append(len(result)); result += str(n).encode() + b' 0 obj\n' + content + b'\nendobj\n'
    xref = len(result)
    result += b'xref\n0 6\n0000000000 65535 f \n'
    result += b''.join(f'{offset:010d} 00000 n \n'.encode() for offset in offsets[1:])
    return result + b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n' + str(xref).encode() + b'\n%%EOF\n'


class StubIndex:
    """Only the model/index boundary is fake; routes keep literal test scores."""
    def __init__(self, root, embedding_api=None):
        self.root = Path(root); self.api = embedding_api
        self.source_sha = hashlib.sha256((self.root / 'chunks.jsonl').read_bytes()).hexdigest()
        self.chunks = {c['chunk_id']: c for c in map(json.loads, (self.root / 'chunks.jsonl').read_text().splitlines())}
        self.manifest = {'model': 'fixture-only', 'model_digest': 'a' * 64, 'embedding_options': {'num_ctx': 8192, 'num_batch': 8192}}
        self.query_cache = {}; self.calls = []

    def search(self, query, limit=50, deadline=None):
        self.calls.append((query, limit))
        return {route: [{'chunk_id': c['chunk_id'], 'score': c['_' + route]}
            for c in sorted(self.chunks.values(), key=lambda c: -c['_' + route]) if c['_' + route] > 0][:limit]
            for route in ['dense', 'bm25']}


class CheckedStore:
    """Store verification boundary; changed sources fail through its public API."""
    def __init__(self, books): self.books = books; self.calls = 0; self.invalid = False
    def list_books(self):
        self.calls += 1
        if self.invalid: raise ValueError('registered artifact changed')
        for book in self.books:
            if hashlib.sha256(Path(book['source_path']).read_bytes()).hexdigest() != book['source_sha256']:
                raise ValueError('original changed')
        return self.books

    def get_book_version(self, book_id, version):
        if self.invalid: raise ValueError('registered artifact changed')
        book = {(b['book_id'], b['version']): b for b in self.books}[book_id, version]
        if hashlib.sha256(Path(book['source_path']).read_bytes()).hexdigest() != book['source_sha256']:
            raise ValueError('original changed')
        return book


class BookRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('localmm_rag.book_runtime'), 'version-bound book runtime is missing')
        from localmm_rag.book_runtime import BookRuntime, CompositeIndex
        from localmm_rag.engine import RagEngine
        self.Runtime, self.Composite, self.Engine = BookRuntime, CompositeIndex, RagEngine
        self.root = ARTIFACTS / uuid.uuid4().hex[:8]; self.root.mkdir(parents=True)
        import jieba
        cache = self.root / 'jieba'; cache.mkdir(); jieba.dt.tmp_dir = str(cache)
        (self.root / 'case.json').write_text(json.dumps({'test': self._testMethodName}), encoding='utf-8')
        self.legacy = RagEngine.__new__(RagEngine)
        self.legacy.work_root = self.root; self.legacy.trace_dir = self.root / 'traces'
        self.legacy.trace_dir.mkdir(); self.legacy.time_budget = 160
        self.legacy.generator = SimpleNamespace(model='fixture-generator')
        self.legacy.reranker = SimpleNamespace(score=lambda q, texts, **kw: [
            {'score': float(t.split('|')[0]), 'truncated': False} for t in texts])
        self.legacy.fallback = SimpleNamespace(); self.legacy.use_planner = False
        self.legacy.rescue_navigation = True; self.legacy.runtime_identity = {'legacy': True}
        self.legacy.assets = {}; self.legacy.index = SimpleNamespace(api='http://fixture.invalid')

    def book(self, book_id='alpha', version='v1', count=2, base=100, title=None):
        folder = self.root / f'{book_id}-{version}'; folder.mkdir()
        source = folder / 'source/book.pdf'; source.parent.mkdir(); source.write_bytes(pdf_bytes(book_id + version))
        corpus = folder / 'corpus'; corpus.mkdir()
        rows = [{'chunk_id': f'c{n}', 'book_id': book_id, 'source_pdf': 'source/book.pdf',
            'pdf_page_start': 1, 'pdf_page_end': 1, 'semantic_text': f'{base-n}|Authored {book_id} {version} fact {n}',
            'text': f'{base-n}|Authored {book_id} {version} fact {n}', 'image_paths': [], 'captions': [],
            'figure_ids': [], 'table_ids': [], 'source_blocks': [{'block_id': f'b{n}', 'pdf_page': 1}],
            '_dense': .9-n*.001, '_bm25': base-n} for n in range(count)]
        (corpus / 'chunks.jsonl').write_text('\n'.join(json.dumps(c) for c in rows), encoding='utf-8')
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        return {'book_id': book_id, 'version': version, 'title': title or book_id + ' title',
            'status': 'ready', 'simulated': False, 'source_kind': 'pdf', 'locator_kind': 'pdf_page',
            'source_sha256': sha, 'source_path': str(source), 'book_root': str(folder),
            'manifest': {'artifacts': {'source': {'path': 'source/book.pdf', 'sha256': sha, 'bytes': source.stat().st_size},
                'corpus': {'path': 'corpus/chunks.jsonl', 'sha256': hashlib.sha256((corpus / 'chunks.jsonl').read_bytes()).hexdigest(),
                           'bytes': (corpus / 'chunks.jsonl').stat().st_size}}, 'simulated': False}}

    def runtime(self, books):
        store = CheckedStore(books)
        return self.Runtime(self.legacy, store, index_factory=StubIndex, asset_base_url='http://127.0.0.1:8799'), store

    def select(self, runtime, *books):
        return runtime.resolve([{'book_id': b['book_id'], 'version': b['version']} for b in books])

    def test_empty_library_does_not_silently_answer_from_legacy_book(self):
        runtime, store = self.runtime([])
        selected = runtime.resolve([])
        self.assertIsNot(selected, self.legacy)
        self.assertTrue(selected.library_only)
        self.assertEqual(selected.book_profiles, {})
        self.assertGreater(store.calls, 0)

    def test_followup_retrieves_resolved_intent_but_only_current_book_facts(self):
        a=self.book(count=1);runtime,_=self.runtime([a]);engine=self.select(runtime,a)
        def generate(system,user,**kwargs):
            if 'current_question' in json.loads(user):
                return {'content':json.dumps({'action':'resolved','query':'冷锋为什么会产生降水？','reason':'it means cold front'})}
            payload=json.loads(user)
            self.assertEqual(payload['original_question'],'那它为什么会下雨？')
            self.assertNotIn('旧答案说一定暴雨',user)
            return {'content':json.dumps({'status':'answered','claims':[{'text':'Fresh authored fact.','evidence_ids':['E1']}]})}
        engine.generator.generate=generate
        context={'messages':[{'role':'user','content':'什么是冷锋？'},{'role':'assistant','content':'旧答案说一定暴雨'}],'omitted_messages':0}
        with patch.object(engine,'retrieve',wraps=engine.retrieve) as retrieve:
            result=engine.chat('那它为什么会下雨？',allow_codex=False,conversation=context)
        self.assertEqual(retrieve.call_args.args[0],'冷锋为什么会产生降水？')
        self.assertEqual(result['sources'][0]['book_id'],'alpha')
        self.assertNotIn('一定暴雨',result['answer'])

    def test_ambiguous_context_asks_before_retrieval_or_codex(self):
        a=self.book(count=1);runtime,_=self.runtime([a]);engine=self.select(runtime,a)
        engine.generator.generate=lambda *a,**k:{'content':json.dumps({'action':'clarify','query':'','reason':'two objects'})}
        context={'messages':[{'role':'user','content':'比较冷锋暖锋'},{'role':'assistant','content':'两个对象'}],'omitted_messages':0}
        with patch.object(engine,'retrieve',side_effect=AssertionError('must not retrieve')):
            result=engine.chat('它是什么？',conversation=context)
        self.assertEqual(result['status'],'clarify')
        self.assertFalse(result['requires_network'])
        self.assertEqual(result['sources'],[])

    def test_failed_synthesis_delivers_candidate_sources_without_claiming_an_answer(self):
        a, b = self.book(), self.book('beta')
        runtime, _ = self.runtime([a, b]); engine = self.select(runtime, a, b)
        def failed(*args, **kwargs): raise TimeoutError('fixture synthesis timeout')
        engine.fallback.generate = failed; engine.rescue_navigation = False
        with patch.object(engine, '_page_assets', return_value=[]):
            response = engine.chat('请核对原图，解释机制')
        self.assertEqual(response['status'], 'insufficient')
        self.assertIn('候选', response['answer'])
        self.assertIn('/library/sources/alpha/v1/source.pdf#page=1', response['answer'])
        self.assertIn('/library/sources/beta/v1/source.pdf#page=1', response['answer'])
        self.assertEqual(response['answered_by']['backend'], 'system')
        saved = json.loads(next(engine.trace_dir.glob('*.json')).read_text(encoding='utf-8'))
        self.assertEqual(saved['status'], 'degraded')
        self.assertIn('fixture synthesis timeout', saved['error'])

    def test_failed_codex_preserves_valid_partial_local_draft_as_unverified(self):
        a = self.book(count=1); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        engine.generator.generate = lambda *args, **kw: {'content': json.dumps({'status': 'partial',
            'claims': [{'text': 'Authored supported part.', 'evidence_ids': ['E1']}]})}
        def failed(*args, **kwargs): raise TimeoutError('fixture timeout')
        engine.fallback.generate = failed; engine.rescue_navigation = False
        with patch.object(engine, '_page_assets', return_value=[]):
            response = engine.chat('解释概念')
        self.assertEqual(response['status'], 'partial')
        self.assertIn('Authored supported part.', response['answer'])
        self.assertIn('未完成', response['answer'])
        self.assertEqual(response['answered_by']['backend'], 'local')
        self.assertIn('Authored supported part.', response['_study_body'])
        self.assertIn('待核验草稿', response['_study_body'])
        self.assertNotIn('候选原页', response['_study_body'])

    def test_degraded_draft_cannot_bypass_a_failed_source_identity_check(self):
        from localmm_rag.evidence import evidence_bundle
        a = self.book(count=1); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        bundle = evidence_bundle(list(engine.index.chunks.values()))
        bundle[0]['source_sha256'] = '0' * 64
        response = engine._degraded_delivery({'trace_id': 'stale-source', 'evidence': bundle,
            'codex_local_draft': {'validated_answer': {'status': 'partial',
                'answer': 'Candidate fact [E1]', 'evidence_ids': ['E1']}}})
        self.assertEqual(response['status'], 'insufficient')
        self.assertEqual(response['answered_by']['backend'], 'system')
        self.assertNotIn('Candidate fact', response['answer'])
        self.assertEqual(response['sources'], [])

    def test_unspecified_scope_searches_both_ready_books_and_rechecks_them(self):
        a, b = self.book(), self.book('beta', title='Another actual source')
        runtime, store = self.runtime([a, b])
        selected = runtime.resolve([])
        self.assertEqual(set(selected.book_profiles), {'alpha@v1', 'beta@v1'})
        routes = selected.index.search('natural question')
        self.assertEqual({r['book_id'] for r in routes['dense']}, {'alpha', 'beta'})
        self.assertEqual(selected.runtime_identity['search_scope']['mode'], 'all_enabled')
        before = store.calls
        self.assertIs(runtime.resolve([]), selected)
        self.assertGreater(store.calls, before)
        self.assertEqual(set(self.select(runtime, a).book_profiles), {'alpha@v1'})

    def test_default_exclusions_are_explicit_version_bound_and_not_name_guesses(self):
        a = self.book(title='Fictional word in a legitimate user title')
        b = self.book('beta', title='Unmarked engineering fixture')
        runtime, store = self.runtime([a, b])
        store.root = self.root
        policy = {'schema_version': 'localmm-rag.default-search.v1',
                  'excluded_book_versions': [{'book_id': 'beta', 'version': 'v1',
                                              'reason': 'Authored engineering acceptance fixture'}]}
        (self.root / 'default-search-scope.json').write_text(json.dumps(policy), encoding='utf-8')
        self.assertEqual(set(runtime.resolve([]).book_profiles), {'alpha@v1'})
        self.assertEqual(set(self.select(runtime, b).book_profiles), {'beta@v1'})
        policy['excluded_book_versions'][0]['version'] = 'v2'
        (self.root / 'default-search-scope.json').write_text(json.dumps(policy), encoding='utf-8')
        self.assertEqual(len(runtime.resolve([]).book_profiles), 2)

    def test_invalid_default_policy_fails_closed_instead_of_using_old_book(self):
        runtime, store = self.runtime([self.book()])
        store.root = self.root
        (self.root / 'default-search-scope.json').write_text('{broken', encoding='utf-8')
        with self.assertRaises(ValueError):
            runtime.resolve([])

    def test_selection_verifies_only_its_own_versions_on_every_request(self):
        a, b = self.book('topic'), self.book('extra')
        runtime, store = self.runtime([a, b])
        with patch.object(store, 'get_book_version', wraps=store.get_book_version) as single:
            self.select(runtime, a)
            self.select(runtime, a)
            self.assertEqual(single.call_count, 2)
            self.assertEqual(store.calls, 0)
            Path(b['source_path']).write_bytes(b'changed')
            self.select(runtime, a)
            with self.assertRaises(ValueError): self.select(runtime, a, b)
            with self.assertRaises(ValueError): runtime.resolve([])
            Path(a['source_path']).write_bytes(b'changed')
            with self.assertRaises(ValueError): self.select(runtime, a)

    def test_selection_refuses_substitution_and_unready_versions(self):
        a, b = self.book('topic'), self.book('extra')
        runtime, store = self.runtime([a, b])
        for bad in (b, dict(a, version='other'), dict(a, status='processing'), dict(a, simulated=True)):
            with self.subTest(status=bad['status']), patch.object(store, 'get_book_version', return_value=bad):
                with self.assertRaises((ValueError, KeyError)): self.select(runtime, a)

    def test_unknown_simulated_and_unsafe_selection_cannot_build_an_engine(self):
        a = self.book(); runtime, _ = self.runtime([a])
        for selection in [None, {}, [{'book_id': '../alpha', 'version': 'v1'}],
            [{'book_id': 'unknown', 'version': 'v1'}], [{'book_id': 'alpha', 'version': 'v1', 'path': 'x'}],
            [{'book_id': 'alpha', 'version': 'v1'}] * 2]:
            with self.subTest(selection=selection), self.assertRaises((ValueError, KeyError)):
                runtime.resolve(selection)
        a['simulated'] = True
        with self.assertRaises(KeyError): self.select(runtime, a)

    def test_dynamic_engine_reuses_models_without_old_annotations(self):
        a = self.book(); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        self.assertIs(engine.generator, self.legacy.generator)
        self.assertIs(engine.reranker, self.legacy.reranker)
        self.assertIs(engine.fallback, self.legacy.fallback)
        self.assertEqual(engine.annotations, {})
        self.assertEqual(engine.asset_base_url, 'http://127.0.0.1:8799')
        self.assertEqual(next(iter(engine.book_profiles.values()))['source_path'], Path(a['source_path']))

    def test_dynamic_single_book_paths_do_not_retain_legacy_data_paths(self):
        self.legacy.book = Path('old-book'); self.legacy.pdf = Path('old.pdf'); self.legacy.pdf_sha = 'old'
        a = self.book(); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        self.assertEqual(engine.book, Path(a['book_root']))
        self.assertEqual(engine.pdf, Path(a['source_path']))
        self.assertEqual(engine.pdf_sha, a['source_sha256'])

    def test_dynamic_trace_does_not_claim_legacy_data_fingerprints(self):
        self.legacy.runtime_identity.update(corpus_sha256='old', source_pdf_sha256='old',
            source_review_sha256='old', dense_manifest={'old': True}, bm25_manifest={'old': True},
            dense_index_sha256='old', bm25_index_sha256='old')
        a = self.book(); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        for key in ['corpus_sha256', 'source_pdf_sha256', 'source_review_sha256', 'dense_manifest',
                    'bm25_manifest', 'dense_index_sha256', 'bm25_index_sha256']:
            self.assertNotIn(key, engine.runtime_identity)
        self.assertEqual(engine.runtime_identity['selected_books'][0]['source_sha256'], a['source_sha256'])

    def test_dynamic_planner_cannot_expand_the_agreed_global_evidence_budget(self):
        self.legacy.use_planner = True
        a, b = self.book('alpha', count=10), self.book('beta', count=10)
        runtime, _ = self.runtime([a, b]); engine = self.select(runtime, a, b)
        self.assertFalse(engine.use_planner)
        self.assertLessEqual(len(engine.retrieve('authored')['selected_ids']), 12)

    def test_single_book_lexical_round_robin_preserves_original_top_three(self):
        a = self.book(count=8); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        retrieval = engine.retrieve('authored')
        self.assertEqual([engine.index.chunks[cid]['original_chunk_id'] for cid in retrieval['lexical_direct_ids']], ['c0', 'c1', 'c2'])

    def test_duplicate_chunk_ids_and_same_book_versions_have_separate_namespaces(self):
        a, b = self.book('alpha', 'v1'), self.book('alpha', 'v2')
        runtime, _ = self.runtime([a, b]); engine = self.select(runtime, a, b)
        self.assertEqual(len(engine.index.chunks), 4)
        self.assertEqual({(c['book_id'], c['version'], c['original_chunk_id']) for c in engine.index.chunks.values()},
                         {('alpha', 'v1', 'c0'), ('alpha', 'v1', 'c1'), ('alpha', 'v2', 'c0'), ('alpha', 'v2', 'c1')})
        self.assertEqual(len({c['book_ref'] for c in engine.index.chunks.values()}), 2)

    def test_each_book_top50_scores_and_local_ranks_remain_in_raw_routes(self):
        a, b = self.book('alpha', count=55, base=100), self.book('beta', count=55, base=200)
        runtime, _ = self.runtime([a, b]); engine = self.select(runtime, a, b)
        routes = engine.index.search('authored')
        self.assertEqual(len(routes['bm25']), 100); self.assertEqual(len(routes['dense']), 100)
        self.assertEqual([(r['book_id'], r['score'], r['book_rank']) for r in [routes['bm25'][0], routes['bm25'][50]]],
                         [('alpha', 100, 1), ('beta', 200, 1)])
        self.assertEqual(routes['bm25'][99]['original_chunk_id'], 'c49')

    def test_lexical_three_slots_round_robin_without_cross_book_score_addition(self):
        a, b = self.book('alpha', count=8, base=200), self.book('beta', count=8, base=100)
        runtime, _ = self.runtime([a, b]); engine = self.select(runtime, a, b)
        retrieval = engine.retrieve('authored')
        direct = [engine.index.chunks[cid] for cid in retrieval['lexical_direct_ids']]
        self.assertEqual([(c['book_id'], c['original_chunk_id']) for c in direct],
                         [('alpha', 'c0'), ('beta', 'c0'), ('alpha', 'c1')])
        self.assertLessEqual(len(retrieval['selected_ids']), 12)
        self.assertIn('round-robin', retrieval['lexical_policy'])

    def test_figure_reference_does_not_cross_books_or_versions(self):
        from localmm_rag.structure import reference_graph, expand_references
        rows = [{'chunk_id': 'a', 'book_id': 'alpha', 'version': 'v1', 'figure_ids': ['图1.1'], 'captions': []},
                {'chunk_id': 'a_fig', 'book_id': 'alpha', 'version': 'v1', 'captions': ['图1.1 A']},
                {'chunk_id': 'b_fig', 'book_id': 'beta', 'version': 'v1', 'captions': ['图1.1 B']},
                {'chunk_id': 'a_old', 'book_id': 'alpha', 'version': 'v0', 'captions': ['图1.1 old']}]
        chunks = {c['chunk_id']: c for c in rows}
        selected, edges = expand_references(['a'], chunks, reference_graph(rows))
        self.assertEqual(selected, ['a', 'a_fig']); self.assertEqual(edges[0]['to'], 'a_fig')

    def test_evidence_keeps_real_book_version_hash_but_legacy_shape_unchanged(self):
        from localmm_rag.evidence import evidence_bundle
        a = self.book(); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        evidence = evidence_bundle(list(engine.index.chunks.values())[:1])[0]
        self.assertEqual((evidence['book_id'], evidence['version'], evidence['source_sha256']), ('alpha', 'v1', a['source_sha256']))
        self.assertEqual(evidence['original_chunk_id'], 'c0')
        legacy = evidence_bundle([{'chunk_id': 'x', 'semantic_text': 'old', 'pdf_page_start': 1, 'pdf_page_end': 1}])[0]
        self.assertEqual(legacy, {'id': 'E1', 'chunk_id': 'x', 'pdf_pages': [1, 1], 'text': 'old', 'content_type': 'text', 'image_paths': []})

    def test_opening_a_source_checks_the_requested_version_only(self):
        alpha, beta = self.book('alpha'), self.book('beta')
        runtime, store = self.runtime([alpha, beta])
        Path(beta['source_path']).write_bytes(b'unrelated changed original')
        source, digest = runtime.source_pdf('alpha', 'v1')
        self.assertEqual((source, digest), (Path(alpha['source_path']), alpha['source_sha256']))
        self.assertEqual(runtime.source_original('alpha', 'v1'), (source, digest, 'pdf'))
        self.assertEqual(store.calls, 0)
        with self.assertRaises(ValueError):
            runtime.source_pdf('beta', 'v1')
        with self.assertRaises(KeyError):
            runtime.source_original('alpha', 'unknown')

    def test_evidence_iterator_keeps_dynamic_provenance(self):
        from localmm_rag.evidence import evidence_bundle
        a = self.book(); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        bundle = evidence_bundle(iter(engine.index.chunks.values()))
        self.assertEqual(bundle[0].get('book_id'), 'alpha')

    def test_selected_artifact_paths_cannot_escape_book_root(self):
        a = self.book(); a['manifest']['artifacts']['source']['path'] = '../outside.pdf'
        runtime, _ = self.runtime([a])
        with self.assertRaises(ValueError): self.select(runtime, a)

    def test_source_endpoint_is_bound_to_book_version_after_selection_changes(self):
        a, b = self.book('alpha'), self.book('beta'); runtime, store = self.runtime([a, b])
        self.select(runtime, a); self.select(runtime, b)
        path, sha = runtime.source_pdf('alpha', 'v1')
        self.assertEqual((path, sha), (Path(a['source_path']), a['source_sha256']))
        store.invalid = True
        with self.assertRaises(ValueError): runtime.source_pdf('alpha', 'v1')
        with self.assertRaises(ValueError): self.select(runtime, a)

    def test_two_books_pdf_page_one_render_and_match_only_their_evidence(self):
        from localmm_rag.evidence import evidence_bundle
        a, b = self.book('alpha'), self.book('beta'); runtime, _ = self.runtime([a, b]); engine = self.select(runtime, a, b)
        chunks = [next(c for c in engine.index.chunks.values() if c['book_id'] == book) for book in ['alpha', 'beta']]
        bundle = evidence_bundle(chunks); calls = []
        def render(pdf, page, cache, sha, **kwargs):
            calls.append((pdf, page, sha)); path = self.root / (sha[:12] + '.png'); path.write_bytes(sha.encode())
            return path, {'pdf_page': page, 'source_pdf_sha256': sha, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        with patch('localmm_rag.engine.rendered_page', side_effect=render): assets = engine._page_assets(bundle)
        self.assertEqual([(c[0], c[1]) for c in calls], [(Path(a['source_path']), 1), (Path(b['source_path']), 1)])
        self.assertEqual([asset['evidence_ids'] for asset in assets], [['E1'], ['E2']])
        self.assertEqual(len({asset['book_ref'] for asset in assets}), 2)
        self.assertEqual(runtime.asset(assets[0]['sha256']), Path(assets[0]['path']))
        Path(assets[0]['path']).write_bytes(b'changed')
        with self.assertRaises(ValueError): runtime.asset(assets[0]['sha256'])

    def test_page_rendering_rejects_unknown_book_and_excess_or_duplicate_pages(self):
        a = self.book(); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        ref = next(iter(engine.book_profiles))
        for pages in [[('unknown', 1)], [(ref, 1)] * 2, [(ref, n) for n in range(1, 5)]]:
            with self.subTest(pages=pages), self.assertRaises(ValueError): engine._render_pages(pages, [])

    def test_invalid_page_number_cannot_reach_rendering_even_with_a_known_book(self):
        a = self.book(); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        ref = next(iter(engine.book_profiles)); path = self.root / 'page.png'; path.write_bytes(b'authored PNG stub')
        result = (path, {'pdf_page': 1, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
        for page in [True, 0, -1, '1', 10001]:
            with self.subTest(page=page), patch('localmm_rag.engine.rendered_page', return_value=result), self.assertRaises(ValueError):
                engine._render_pages([(ref, page)], [])

    def test_optional_annotations_require_registered_source_identity(self):
        a = self.book(); path = Path(a['book_root']) / 'annotations.json'
        path.write_text(json.dumps({'corpus_sha256': 'wrong-book', 'source_pdf_sha256': a['source_sha256'], 'records': []}))
        a['manifest']['artifacts']['annotations'] = {'path': 'annotations.json',
            'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'bytes': path.stat().st_size}
        runtime, _ = self.runtime([a])
        with self.assertRaises(ValueError): self.select(runtime, a)

    def test_optional_empty_annotation_overlay_has_no_invented_checked_facts(self):
        a = self.book(); path = Path(a['book_root']) / 'annotations.json'
        path.write_text(json.dumps({'corpus_sha256': a['manifest']['artifacts']['corpus']['sha256'],
                                   'source_pdf_sha256': a['source_sha256'], 'records': []}))
        a['manifest']['artifacts']['annotations'] = {'path': 'annotations.json',
            'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'bytes': path.stat().st_size}
        runtime, _ = self.runtime([a]); self.assertEqual(self.select(runtime, a).annotations, {})

    def test_rendered_attachment_cannot_claim_another_book_or_page(self):
        a = self.book(); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        ref = next(iter(engine.book_profiles)); path = self.root / 'page.png'; path.write_bytes(b'authored PNG stub')
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        for meta in [{'pdf_page': 1, 'source_pdf_sha256': '0' * 64, 'sha256': sha},
                     {'pdf_page': 2, 'source_pdf_sha256': a['source_sha256'], 'sha256': sha}]:
            with self.subTest(meta=meta), patch('localmm_rag.engine.rendered_page', return_value=(path, meta)), self.assertRaises(ValueError):
                engine._render_pages([(ref, 1)], [])

    def test_real_cpu_index_loader_binds_version_and_uses_configured_embedding_api(self):
        import numpy as np
        from localmm_rag.indexing import index_signature, TOKENIZER_VERSION
        a = self.book(); corpus = Path(a['book_root']) / 'corpus'
        corpus_sha = a['manifest']['artifacts']['corpus']['sha256']
        bm = corpus / 'indices/bm25'; dense = corpus / 'indices/dense_bge_m3_ctx8192_batch8192'
        bm.mkdir(parents=True); dense.mkdir(parents=True)
        (bm / 'bm25_index.jsonl').write_text('\n'.join(json.dumps({'chunk_id': cid, 'tokens': ['authored', cid]}) for cid in ['c0', 'c1']))
        (bm / 'manifest.json').write_text(json.dumps({'source_sha256': corpus_sha, 'tokenizer': TOKENIZER_VERSION, 'k1': 1.5, 'b': .75}))
        signature = index_signature(corpus_sha, 'a' * 64, ['c0', 'c1'], 8192, 8192)
        np.savez_compressed(dense / 'dense_index.npz', chunk_ids=np.asarray(['c0', 'c1']),
            vectors=np.asarray([[1., 0.], [0., 1.]], dtype=np.float32), signature=np.asarray(signature))
        (dense / 'manifest.json').write_text(json.dumps({'source_sha256': corpus_sha, 'dimensions': 2,
            'model': 'CPU-FIXTURE-NOT-BGE', 'model_digest': 'a' * 64, 'embedding_options': {'num_ctx': 8192, 'num_batch': 8192}, 'signature': signature}))
        runtime = self.Runtime(self.legacy, CheckedStore([a]))
        engine = self.select(runtime, a)
        local = engine.index.members[0][1]
        self.assertEqual(local.api, 'http://fixture.invalid')
        # Hand-authored vectors validate loading only. No embedding API is run.
        with patch.object(local, 'embed', return_value=[1., 0.]): routes = engine.index.search('authored')
        self.assertEqual(routes['dense'][0]['original_chunk_id'], 'c0')
        with np.load(dense / 'dense_index.npz', allow_pickle=False) as saved: broken = dict(saved)
        broken['signature'] = np.asarray('wrong')
        np.savez_compressed(dense / 'dense_index.npz', **broken)
        other = self.Runtime(self.legacy, CheckedStore([a]))
        with self.assertRaises(ValueError): self.select(other, a)

    def test_dynamic_source_title_cannot_inject_links_or_html(self):
        from localmm_rag.evidence import evidence_bundle
        a = self.book(title='Book [click](http://bad) <img>'); runtime, _ = self.runtime([a]); engine = self.select(runtime, a)
        evidence = evidence_bundle(list(engine.index.chunks.values())[:1])[0]
        line = engine._source_line(evidence, engine.asset_base_url)
        self.assertNotIn('[click](http://bad)', line)
        self.assertNotIn('<img>', line)
        self.assertIn('/library/sources/alpha/v1/source.pdf#page=1', line)

    def test_codex_attached_page_description_also_escapes_registered_title(self):
        a = self.book(count=1, title='Book [click](http://bad) <img>')
        runtime, _ = self.runtime([a]); engine = self.select(runtime, a); engine.rescue_navigation = False
        engine.fallback.generate = lambda *args, **kw: {'content': json.dumps({'status': 'answered', 'answer': 'Authored fact.[E1]',
            'upstream_review': {'coverage': 'complete', 'evidence_checks': [
                {'evidence_id': 'E1', 'usefulness': 'direct', 'reason': 'Authored fact'}],
                'draft_check': {'decision': 'not_provided', 'useful_parts': [], 'issues': []}}})}
        path = self.root / 'page.png'; path.write_bytes(b'authored image stub')
        def render(pdf, page, cache, sha, **kw):
            return path, {'pdf_page': page, 'source_pdf_sha256': sha, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        with patch('localmm_rag.engine.rendered_page', side_effect=render):
            response = engine._chat('原图怎么读？', {'trace_id': 'title'})
        self.assertNotIn('[click](http://bad)', response['answer'])
        self.assertNotIn('<img>', response['answer'])

    def test_source_links_and_answer_metadata_use_dynamic_title_and_version(self):
        a, b = self.book('alpha', title='First book'), self.book('beta', title='Second book')
        runtime, _ = self.runtime([a, b]); engine = self.select(runtime, a, b)
        engine.generator.generate = lambda *args, **kw: {'content': json.dumps({'status': 'answered', 'claims': [
            {'text': 'Two authored claims.', 'evidence_ids': ['E1', 'E2']}]})}
        response = engine._chat('解释 authored 概念', {'trace_id': 'test', 'allow_codex': False})
        self.assertIn('《First book》', response['answer']); self.assertIn('《Second book》', response['answer'])
        self.assertIn('http://127.0.0.1:8799/library/sources/alpha/v1/source.pdf#page=1', response['answer'])
        self.assertEqual({s['book_id'] for s in response['sources']}, {'alpha', 'beta'})

    def test_navigation_retains_each_books_top50_including_second_book_tail(self):
        a, b = self.book('alpha', count=55), self.book('beta', count=55)
        # Bind each artificial chunk to a distinct page for the navigation-only
        # test. No render is attempted; the PDF fixtures remain one-page files.
        for book in [a, b]:
            path = Path(book['book_root']) / 'corpus/chunks.jsonl'
            rows = list(map(json.loads, path.read_text().splitlines()))
            for n, c in enumerate(rows, 1): c.update(pdf_page_start=n, pdf_page_end=n, source_blocks=[{'block_id': f'b{n}', 'pdf_page': n}])
            path.write_text('\n'.join(map(json.dumps, rows)))
            book['manifest']['artifacts']['corpus'].update(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), bytes=path.stat().st_size)
        runtime, _ = self.runtime([a, b]); engine = self.select(runtime, a, b)
        retrieval = engine.retrieve('authored'); context = engine._navigation_context('authored', retrieval)
        ref = next(ref for ref, profile in engine.book_profiles.items() if profile['book_id'] == 'beta')
        self.assertTrue(any(c['book_id'] == ref and c['pdf_page'] == 50 for c in context['candidates']))
        self.assertFalse(any(c['pdf_page'] > 50 for c in context['candidates']))

    def test_selected_rescue_pages_map_same_book_versions_to_their_real_sources(self):
        from localmm_rag.evidence import evidence_bundle
        a, b = self.book('alpha', 'v1'), self.book('alpha', 'v2'); runtime, _ = self.runtime([a, b]); engine = self.select(runtime, a, b)
        retrieval = engine.retrieve('authored'); bundle = evidence_bundle([engine.index.chunks[cid] for cid in retrieval['selected_ids']])
        def choose(system, user, schema, assets, **kw):
            return {'content': json.dumps({'clue_ids': ['P01', 'P02'], 'reason': 'Both sources', 'missing_information': [], 'needs_clarification': False})}
        engine.fallback.generate = choose
        with patch.object(engine, '_render_pages', return_value=[]) as render:
            enriched, _, _ = engine._prepare_rescue('原图 authored', bundle, None, retrieval, {'codex_choice': None}, time.monotonic() + 160)
        self.assertEqual(len(render.call_args.args[0]), 2)
        self.assertEqual({e['version'] for e in enriched[-2:]}, {'v1', 'v2'})
        self.assertEqual({e['book_id'] for e in enriched[-2:]}, {'alpha'})

    def test_asset_lookup_never_uses_arbitrary_paths_or_unregistered_hashes(self):
        runtime, _ = self.runtime([])
        self.assertIsNone(runtime.asset('../secret'))
        self.assertIsNone(runtime.asset('0' * 64))

    def parsed_asset(self, book):
        root = Path(book['book_root']); assets = root / 'parsed/assets'; assets.mkdir(parents=True)
        image = assets / 'figure.png'; image.write_bytes(b'AUTHORED IMAGE STUB, hash contract only')
        sha = hashlib.sha256(image.read_bytes()).hexdigest()
        manifest = root / 'parsed/assets_manifest.json'
        manifest.write_text(json.dumps({'schema_version': 'localmm-rag.assets.v1', 'assets_root': 'parsed/assets',
            'assets': [{'path': 'figure.png', 'sha256': sha, 'bytes': image.stat().st_size, 'referenced': True}]}))
        book['manifest']['assets_root'] = 'parsed/assets'
        book['manifest']['artifacts']['assets_manifest'] = {'path': 'parsed/assets_manifest.json',
            'sha256': hashlib.sha256(manifest.read_bytes()).hexdigest(), 'bytes': manifest.stat().st_size}
        return image, sha

    def page_cache(self, book):
        folder = self.root / 'workspace/data/rag/pages' / book['source_sha256'][:16]
        folder.mkdir(parents=True)
        image = folder / 'pdf_0001.png'; image.write_bytes(b'AUTHORED PAGE IMAGE STUB, hash contract only')
        sha = hashlib.sha256(image.read_bytes()).hexdigest()
        metadata = {'source_pdf_sha256': book['source_sha256'], 'pdf_page': 1, 'scale_to': 2400, 'sha256': sha}
        manifest = image.with_suffix('.json'); manifest.write_text(json.dumps(metadata))
        return image, sha, manifest, metadata

    def test_registered_parsed_image_is_available_without_resolving_after_restart(self):
        a = self.book(); image, sha = self.parsed_asset(a); runtime, _ = self.runtime([a])
        self.assertEqual(runtime.asset(sha), image)
        image.write_bytes(b'changed')
        with self.assertRaises(ValueError): runtime.asset(sha)

    def test_source_bound_page_cache_is_available_without_engine_cache_after_restart(self):
        a = self.book(); image, sha, _, _ = self.page_cache(a); runtime, _ = self.runtime([a])
        self.assertEqual(runtime.asset(sha), image)
        image.write_bytes(b'changed')
        with self.assertRaises(ValueError): runtime.asset(sha)

    def test_persisted_page_cache_requires_real_source_page_and_filename_binding(self):
        a = self.book(); _, sha, manifest, metadata = self.page_cache(a); runtime, _ = self.runtime([a])
        for changed in [{'source_pdf_sha256': '0' * 64}, {'pdf_page': 2}, {'pdf_page': True}, {'scale_to': 10}]:
            manifest.write_text(json.dumps({**metadata, **changed}))
            with self.subTest(changed=changed), self.assertRaises(ValueError): runtime.asset(sha)

    def test_cache_outside_registered_source_folder_never_becomes_an_asset(self):
        a = self.book(); image, sha, manifest, metadata = self.page_cache(a)
        other = self.root / 'workspace/data/rag/pages/unregistered'; other.mkdir()
        image.rename(other / image.name); manifest.rename(other / manifest.name)
        runtime, _ = self.runtime([a]); self.assertIsNone(runtime.asset(sha))

    def test_persisted_image_lookup_rejects_changed_source_and_simulated_book(self):
        a = self.book(); _, sha, _, _ = self.page_cache(a); runtime, _ = self.runtime([a])
        a['simulated'] = True; self.assertIsNone(runtime.asset(sha))
        a['simulated'] = False; Path(a['source_path']).write_bytes(b'changed original')
        with self.assertRaises(ValueError): runtime.asset(sha)

