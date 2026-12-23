"""Durable ingestion state contracts; authored bytes, no parser/model/network."""
from __future__ import annotations
import copy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
ARTIFACTS = Path(os.environ.get('LOCALMM_STORE_TEST_ARTIFACTS') or ROOT / '.test-artifacts/library-store')


class LibraryStoreTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('localmm_rag.library_store'), 'persistent library store is missing')
        from localmm_rag.library_store import LibraryStore
        self.Store = LibraryStore
        self.root = ARTIFACTS / uuid.uuid4().hex[:8]
        self.store = LibraryStore(self.root)
        (self.root / 'case.json').write_text(json.dumps({'test': self._testMethodName}), encoding='utf-8')

    def upload(self, filename='sample.pdf', content=b'%PDF-1.4\nAuthored synthetic fixture, no model invocation.\n'):
        return self.store.save_upload(filename, content)

    def task(self, filename='sample.pdf'):
        upload = self.upload(filename)
        return self.store.create_task(upload['upload_id'], 'Synthetic book', tier='auto')

    def indexing(self, filename='sample.pdf'):
        task = self.task(filename)
        for stage in ['parsing', 'normalizing', 'indexing']:
            task = self.store.transition(task['task_id'], stage, {'fixture': True})
        return task

    def manifest(self, task, *, book_id='synthetic', version='v1', image=False):
        # Existing stdlib corpus builder supplies real coverage/provenance. Dense
        # bytes are deliberately simulated and never claimed as BGE inference.
        from localmm_rag.corpus_v2 import build_corpus
        from localmm_rag.indexing import index_signature
        attempt = Path(task['attempt_root'])
        source = attempt / 'source/book.pdf'
        source.parent.mkdir()
        source.write_bytes(self.store.read_source(task['upload_id']))
        normalized = attempt / 'normalized/document.json'
        normalized.parent.mkdir()
        document = {'book': {'book_id': book_id, 'title': task['title']}, 'segment': {'segment_id': 'full'},
                    'source': {'pdf': 'source/book.pdf', 'markdown': 'parsed/book.md'},
                    'pages': [{'page_idx': 0, 'pdf_page': 1, 'blocks': [
                        {'block_id': 'b0', 'type': 'text', 'text': 'A synthetic supported claim.', 'page_idx': 0,
                         'pdf_page': 1, 'html': None, 'captions': [], 'image_paths': []}]}]}
        if image:
            document['pages'][0]['blocks'].append({'block_id': 'figure', 'type': 'image', 'text': 'Synthetic figure',
                'page_idx': 0, 'pdf_page': 1, 'html': None, 'captions': [], 'image_paths': ['images/figure.png']})
        normalized.write_text(json.dumps(document), encoding='utf-8')
        build_corpus(attempt)
        corpus = attempt / 'corpus/versions/full_v2'
        corpus_sha = hashlib.sha256((corpus / 'chunks.jsonl').read_bytes()).hexdigest()
        rows = [json.loads(line) for line in (corpus / 'chunks.jsonl').read_text(encoding='utf-8').splitlines()]
        chunk_id = rows[0]['chunk_id']
        dense_ids = [row['chunk_id'] for row in rows if row['semantic_text'].strip()]
        bm = corpus / 'indices/bm25'
        dense = corpus / 'indices/dense_bge_m3_ctx8192_batch8192'
        bm.mkdir(parents=True)
        dense.mkdir(parents=True)
        (bm / 'bm25_index.jsonl').write_text(json.dumps({'chunk_id': chunk_id, 'tokens': ['synthetic']}) + '\n', encoding='utf-8')
        (bm / 'manifest.json').write_text(json.dumps({'source_sha256': corpus_sha, 'indexed_chunks': 1,
            'tokenizer': 'jieba-han-bigram-v1', 'k1': 1.5, 'b': 0.75}), encoding='utf-8')
        (dense / 'dense_index.npz').write_bytes(b'SIMULATED INDEX: not model vectors')
        (dense / 'manifest.json').write_text(json.dumps({'source_sha256': corpus_sha, 'embedded_chunks': len(dense_ids),
            'total_chunks': len(rows), 'dimensions': 1024, 'model': 'bge-m3:567m-fp16', 'model_digest': 'f' * 64,
            'signature': index_signature(corpus_sha, 'f' * 64, dense_ids, 8192, 8192),
            'truncate': False, 'embedding_options': {'num_ctx': 8192, 'num_batch': 8192}}), encoding='utf-8')
        paths = {'source': source, 'normalized': normalized, 'corpus': corpus / 'chunks.jsonl',
                 'coverage': corpus / 'coverage.json', 'corpus_manifest': corpus / 'manifest.json',
                 'bm25_index': bm / 'bm25_index.jsonl', 'bm25_manifest': bm / 'manifest.json',
                 'dense_index': dense / 'dense_index.npz', 'dense_manifest': dense / 'manifest.json'}
        artifacts = {name: {'path': str(path.relative_to(attempt)).replace('\\', '/'),
            'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'bytes': path.stat().st_size} for name, path in paths.items()}
        result = {'schema_version': 'localmm-rag.book-ready.v1', 'book_id': book_id, 'version': version,
                'source_sha256': task['source_sha256'], 'source_kind': 'pdf', 'locator_kind': 'pdf_page',
                'simulated': True, 'artifacts': artifacts}
        if image:
            asset_root = attempt / 'parsed/assets'
            figure = asset_root / 'images/figure.png'
            figure.parent.mkdir(parents=True)
            figure.write_bytes(b'SIMULATED PNG bytes for hash contract only')
            self.attach_assets(task, result, {'schema_version': 'localmm-rag.assets.v1', 'assets_root': 'parsed/assets',
                'assets': [{'path': 'images/figure.png', 'sha256': hashlib.sha256(figure.read_bytes()).hexdigest(),
                            'bytes': figure.stat().st_size, 'referenced': True}]})
        return result

    def attach_assets(self, task, manifest, payload):
        path = Path(task['attempt_root']) / 'parsed/assets_manifest.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(payload).encode('utf-8')
        path.write_bytes(content)
        manifest['assets_root'] = 'parsed/assets'
        manifest['artifacts']['assets_manifest'] = {'path': 'parsed/assets_manifest.json',
            'sha256': hashlib.sha256(content).hexdigest(), 'bytes': len(content)}

    def test_bound_asset_manifest_allows_a_simulated_image_version(self):
        task = self.indexing()
        book = self.store.register_book(task['task_id'], self.manifest(task, image=True))
        self.assertTrue(book['simulated'])
        self.assertEqual(self.store.list_books(), [])

    def test_no_image_pdf_accepts_an_empty_bound_asset_manifest(self):
        task = self.indexing()
        manifest = self.manifest(task)
        (Path(task['attempt_root']) / 'parsed/assets').mkdir(parents=True)
        self.attach_assets(task, manifest, {'schema_version': 'localmm-rag.assets.v1', 'assets_root': 'parsed/assets', 'assets': []})
        self.assertEqual(self.store.register_book(task['task_id'], manifest)['status'], 'ready')

    def test_image_version_requires_asset_manifest_binding(self):
        task = self.indexing()
        manifest = self.manifest(task, image=True)
        manifest['artifacts'].pop('assets_manifest')
        with self.assertRaises(ValueError):
            self.store.register_book(task['task_id'], manifest)

    def test_bad_asset_manifest_cannot_register_a_version(self):
        for mutation in ['wrong_root', 'escape', 'wrong_hash', 'missing_ref', 'duplicate', 'wrong_referenced']:
            task = self.indexing()
            manifest = self.manifest(task, book_id='assets' + uuid.uuid4().hex[:8], image=True)
            metadata = json.loads((Path(task['attempt_root']) / manifest['artifacts']['assets_manifest']['path']).read_text())
            if mutation == 'wrong_root':
                metadata['assets_root'] = 'parsed/other'
                (Path(task['attempt_root']) / 'parsed/other').mkdir()
            elif mutation == 'escape':
                metadata['assets'][0]['path'] = '../outside.png'
            elif mutation == 'wrong_hash':
                metadata['assets'][0]['sha256'] = '0' * 64
            elif mutation == 'missing_ref':
                metadata['assets'] = []
            elif mutation == 'duplicate':
                metadata['assets'].append(copy.deepcopy(metadata['assets'][0]))
            elif mutation == 'wrong_referenced':
                metadata['assets'][0]['referenced'] = False
            self.refresh_artifact(task, manifest, 'assets_manifest', json.dumps(metadata).encode())
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.store.register_book(task['task_id'], manifest)

    def test_ready_version_revalidation_detects_changed_asset_bytes(self):
        task = self.indexing()
        book = self.store.register_book(task['task_id'], self.manifest(task, image=True))
        (Path(task['attempt_root']) / 'parsed/assets/images/figure.png').write_bytes(b'changed pixels')
        # This is the same validator used by list_books/ready reuse. Keep the
        # fixture explicitly simulated instead of inventing a real model run.
        with self.assertRaises(ValueError):
            self.store._validate_manifest(self.store.get_task(task['task_id']), book['manifest'],
                                          self.store.verify_upload(task['upload_id']))

    def refresh_artifact(self, task, manifest, name, content):
        item = manifest['artifacts'][name]
        path = Path(task['attempt_root']) / item['path']
        path.write_bytes(content)
        item.update(sha256=hashlib.sha256(content).hexdigest(), bytes=len(content))

    def test_upload_is_hashed_uuid_named_and_survives_reopen(self):
        upload = self.upload(filename='资料.PDF')
        path = Path(upload['source_path'])
        self.assertEqual(path.name, 'source.pdf')
        self.assertEqual(path.parent.name, upload['upload_id'])
        self.assertEqual(upload['extension'], 'pdf')
        self.assertEqual(upload['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
        reopened = self.Store(self.root)
        self.assertEqual(reopened.read_source(upload['upload_id']), path.read_bytes())
        self.assertNotIn('source_path', reopened.public_record(upload))

    def test_invalid_uploads_do_not_create_registered_originals(self):
        for filename, content in [('../book.pdf', b'x'), ('C:\\book.pdf', b'x'), ('a.exe', b'x'),
                                  ('a.pdf', b''), ('nul.pdf', b'x'), ('a.pdf\x00', b'x')]:
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                self.store.save_upload(filename, content)
        self.assertEqual(list((self.root / 'uploads').iterdir()), [])
        limited = self.Store(self.root, max_upload_bytes=4, supported_extensions=['txt'])
        with self.assertRaises(ValueError):
            limited.save_upload('a.txt', b'12345')
        with self.assertRaises(ValueError):
            limited.save_upload('a.pdf', b'1234')
        self.assertEqual(limited.save_upload('a.txt', b'1234')['bytes'], 4)

    def test_changed_source_cannot_be_read_or_used_for_a_new_task(self):
        upload = self.upload()
        Path(upload['source_path']).write_bytes(b'changed')
        for action in [lambda: self.store.verify_upload(upload['upload_id']),
                       lambda: self.store.read_source(upload['upload_id']),
                       lambda: self.store.create_task(upload['upload_id'], 'book')]:
            with self.assertRaises(ValueError):
                action()
        self.assertEqual(self.store.list_tasks(), [])

    def test_task_and_events_are_durable_with_explicit_stage(self):
        task = self.task()
        self.assertEqual(task['stage'], 'queued')
        self.assertEqual(task['attempt'], 1)
        self.store.transition(task['task_id'], 'parsing', {'remote_job_id': 'synthetic-private-job'})
        restored = self.Store(self.root).get_task(task['task_id'])
        self.assertEqual(restored['stage'], 'parsing')
        self.assertEqual([event['stage'] for event in restored['events']], ['queued', 'parsing'])
        self.assertEqual(restored['events'][-1]['details']['remote_job_id'], 'synthetic-private-job')
        public = self.store.public_record(restored)
        self.assertEqual(public['stage'], 'parsing')
        self.assertFalse({'source_path', 'attempt_root', 'events', 'remote_job_id'} & set(public))

    def test_existing_attempt_path_remains_bound_after_layout_change(self):
        task = self.task()
        old_root = self.root / 'tasks' / task['task_id'] / 'attempts' / task['attempt_id']
        old_root.mkdir(parents=True)
        (old_root / 'old.raw').write_bytes(b'preserved earlier checkpoint')
        with sqlite3.connect(self.root / 'library.sqlite3') as database:
            record = json.loads(database.execute('SELECT record FROM tasks WHERE task_id=?', (task['task_id'],)).fetchone()[0])
            record.pop('attempt_relative_path', None)
            record['attempt_root'] = str(old_root)
            database.execute('UPDATE tasks SET record=? WHERE task_id=?', (json.dumps(record), task['task_id']))
        restored = self.Store(self.root).get_task(task['task_id'])
        self.assertEqual(Path(restored['attempt_root']), old_root)
        self.assertEqual((Path(restored['attempt_root']) / 'old.raw').read_bytes(), b'preserved earlier checkpoint')

    def test_illegal_stage_skips_backwards_and_direct_ready_are_rejected(self):
        task = self.task()
        for stage in ['indexing', 'ready', 'invented']:
            with self.subTest(stage=stage), self.assertRaises(ValueError):
                self.store.transition(task['task_id'], stage)
        self.store.transition(task['task_id'], 'parsing')
        with self.assertRaises(ValueError):
            self.store.transition(task['task_id'], 'queued')

    def test_failure_retry_creates_new_task_attempt_and_keeps_original(self):
        task = self.task()
        raw = Path(task['attempt_root']) / 'failure.raw'
        raw.write_bytes(b'preserve this failed artifact')
        failed = self.store.transition(task['task_id'], 'failed', {'error_code': 'parse_failed', 'error': 'private D:\\data\\trace'})
        retry = self.store.retry_task(task['task_id'])
        self.assertNotEqual(retry['task_id'], task['task_id'])
        self.assertNotEqual(retry['attempt_root'], task['attempt_root'])
        self.assertEqual(retry['attempt'], 2)
        self.assertEqual(retry['parent_task_id'], task['task_id'])
        self.assertEqual(self.store.get_task(task['task_id'])['stage'], 'failed')
        self.assertEqual(raw.read_bytes(), b'preserve this failed artifact')
        self.assertEqual(self.store.public_record(failed)['error_code'], 'parse_failed')
        self.assertNotIn('D:\\data', self.store.public_record(failed)['error_message'])
        with self.assertRaises(ValueError):
            self.store.transition(task['task_id'], 'queued')
        with self.assertRaises(ValueError):
            self.store.retry_task(retry['task_id'])

    def test_old_failed_attempt_reuses_verified_success_without_another_parse(self):
        failed=self.task()
        self.store.transition(failed['task_id'],'failed',{'error_code':'parse_failed'})
        recovered=self.store.retry_task(failed['task_id'])
        for stage in ('parsing','normalizing','indexing'):
            recovered=self.store.transition(recovered['task_id'],stage)
        manifest=self.manifest(recovered)
        # Registry-policy fixture only: no real embedding/model run is claimed.
        manifest['simulated']=False
        self.store.register_book(recovered['task_id'],manifest)
        count=len(self.store.list_tasks())
        result=self.store.retry_task(failed['task_id'])
        self.assertEqual(result['task_id'],recovered['task_id'])
        self.assertEqual(result['stage'],'ready')
        self.assertEqual(len(self.store.list_tasks()),count)
        self.assertEqual(self.store.get_task(failed['task_id'])['stage'],'failed')
        # Ready reuse must still verify bytes, not trust the word "ready".
        Path(self.store.verify_upload(failed['upload_id'])['source_path']).write_bytes(b'changed')
        with self.assertRaises((ValueError,OSError)):
            self.store.retry_task(failed['task_id'])

    def test_repeated_retry_reuses_active_attempt_instead_of_queueing_duplicate(self):
        failed=self.task()
        self.store.transition(failed['task_id'],'failed',{'error_code':'parse_failed'})
        active=self.store.retry_task(failed['task_id'])
        for stage in ('queued','parsing','normalizing','indexing'):
            if stage!='queued':self.store.transition(active['task_id'],stage)
            result=self.store.retry_task(failed['task_id'])
            self.assertEqual(result['task_id'],active['task_id'])
            self.assertEqual(len(self.store.list_tasks()),2)

    def test_recovery_is_explicit_and_preserves_queued_tasks(self):
        active, queued = self.task(), self.task()
        self.store.transition(active['task_id'], 'parsing')
        reopened = self.Store(self.root)
        self.assertEqual(reopened.get_task(active['task_id'])['stage'], 'parsing')
        recovered = reopened.recover_incomplete()
        self.assertEqual([r['task_id'] for r in recovered], [active['task_id']])
        self.assertEqual(reopened.get_task(active['task_id'])['stage'], 'interrupted')
        self.assertEqual(reopened.get_task(queued['task_id'])['stage'], 'queued')
        self.assertEqual(reopened.retry_task(active['task_id'])['attempt'], 2)

    def test_stage_and_event_rollback_together_on_database_failure(self):
        task = self.task()
        # SQLite fault injection at the persistence boundary, not a mocked store.
        with sqlite3.connect(self.root / 'library.sqlite3') as database:
            database.execute("CREATE TRIGGER reject_task_update BEFORE UPDATE ON tasks BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.transition(task['task_id'], 'parsing')
        restored = self.store.get_task(task['task_id'])
        self.assertEqual(restored['stage'], 'queued')
        self.assertEqual(len(restored['events']), 1)

    def test_simulated_registration_is_persistent_but_not_ui_selectable(self):
        task = self.indexing()
        manifest = self.manifest(task)
        book = self.store.register_book(task['task_id'], manifest)
        self.assertEqual(book['status'], 'ready')
        self.assertTrue(book['simulated'])
        self.assertEqual(book['book_root'], task['attempt_root'])
        self.assertEqual(self.Store(self.root).get_task(task['task_id'])['stage'], 'ready')
        self.assertEqual(self.store.list_books(), [])
        with self.assertRaises(ValueError):
            self.store.public_record(book)
        with self.assertRaises(ValueError):
            self.store.register_book(task['task_id'], manifest)

    def test_passed_flag_without_bound_artifacts_cannot_register(self):
        task = self.indexing()
        with self.assertRaises(ValueError):
            self.store.register_book(task['task_id'], {'checks': {'passed': True}})
        self.assertEqual(self.store.get_task(task['task_id'])['stage'], 'indexing')

    def test_source_copy_must_equal_the_uploaded_original(self):
        task = self.indexing()
        manifest = self.manifest(task)
        self.refresh_artifact(task, manifest, 'source', b'wrong original')
        with self.assertRaises(ValueError):
            self.store.register_book(task['task_id'], manifest)
        self.assertEqual(self.store.get_task(task['task_id'])['stage'], 'indexing')

    def test_artifact_escape_or_wrong_hash_cannot_register(self):
        task = self.indexing()
        good = self.manifest(task)
        for replacement in [{'path': '../private.json'}, {'path': 'C:\\private.json'}, {'sha256': '0' * 64}]:
            bad = copy.deepcopy(good)
            bad['artifacts']['normalized'].update(replacement)
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                self.store.register_book(task['task_id'], bad)

    def test_source_mutation_after_indexing_prevents_ready(self):
        task = self.indexing()
        manifest = self.manifest(task)
        Path(task['source_path']).write_bytes(b'changed after indexing')
        with self.assertRaises(ValueError):
            self.store.register_book(task['task_id'], manifest)

    def test_coverage_is_recomputed_instead_of_trusting_report_passed(self):
        task = self.indexing()
        manifest = self.manifest(task)
        # Keep a valid nonempty corpus/index; introduce an uncovered source list
        # while leaving the stored coverage report's passed=True untouched.
        normalized = json.loads((Path(task['attempt_root']) / manifest['artifacts']['normalized']['path']).read_text())
        normalized['pages'][0]['blocks'].append({'block_id': 'omitted', 'type': 'list',
            'text': 'A required condition omitted from chunks.', 'page_idx': 0, 'pdf_page': 1,
            'html': None, 'captions': [], 'image_paths': []})
        self.refresh_artifact(task, manifest, 'normalized', json.dumps(normalized).encode())
        cm = json.loads((Path(task['attempt_root']) / manifest['artifacts']['corpus_manifest']['path']).read_text())
        cm['inputs']['normalized'] = {k: manifest['artifacts']['normalized'][k] for k in ['path', 'sha256', 'bytes']}
        self.refresh_artifact(task, manifest, 'corpus_manifest', json.dumps(cm).encode())
        with self.assertRaises(ValueError):
            self.store.register_book(task['task_id'], manifest)

    def test_repeated_paths_are_bound_once_per_call_but_every_value_is_checked(self):
        from localmm_rag import library_store as store
        original=(self.root/'example.pdf').resolve()
        original.write_bytes(b'example')
        same=['example.pdf']*500
        with patch.object(store,'_contained',wraps=store._contained) as check:
            store._check_source_locators(self.root,same+['./example.pdf'],original)
            self.assertEqual(check.call_count,2)
            store._check_source_locators(self.root,same,original)
            self.assertEqual(check.call_count,3)
        for bad in ['another.pdf','../example.pdf',None,False,{},['example.pdf'],'']:
            with self.assertRaises(ValueError):
                store._check_source_locators(self.root,same+[bad],original)
        with self.assertRaises(ValueError):
            store._check_source_locators(self.root,[],original)

    def test_normalized_source_locator_must_bind_the_attempt_original(self):
        task = self.indexing()
        manifest = self.manifest(task)
        normalized = json.loads((Path(task['attempt_root']) / manifest['artifacts']['normalized']['path']).read_text())
        normalized['source']['pdf'] = 'source/unrelated.pdf'
        self.refresh_artifact(task, manifest, 'normalized', json.dumps(normalized).encode())
        cm = json.loads((Path(task['attempt_root']) / manifest['artifacts']['corpus_manifest']['path']).read_text())
        cm['inputs']['normalized']['sha256'] = manifest['artifacts']['normalized']['sha256']
        self.refresh_artifact(task, manifest, 'corpus_manifest', json.dumps(cm).encode())
        with self.assertRaises(ValueError):
            self.store.register_book(task['task_id'], manifest)

    def test_nonpositive_or_boolean_index_counts_do_not_pass(self):
        for name, field, value in [('dense_manifest', 'dimensions', 0), ('dense_manifest', 'embedded_chunks', True),
                                   ('dense_manifest', 'total_chunks', True), ('bm25_manifest', 'indexed_chunks', True)]:
            task = self.indexing()
            bad = self.manifest(task, book_id='meta' + uuid.uuid4().hex[:8])
            metadata = json.loads((Path(task['attempt_root']) / bad['artifacts'][name]['path']).read_text())
            metadata[field] = value
            self.refresh_artifact(task, bad, name, json.dumps(metadata).encode())
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.store.register_book(task['task_id'], bad)

    def test_public_task_never_echoes_unclassified_raw_error(self):
        task = self.task()
        task.update(error_code=None, error_message='private D:\\data\\trace or account data')
        self.assertIsNone(self.store.public_record(task)['error_message'])

    def test_worker_actionable_error_codes_hide_private_details(self):
        for code in ['dependency_missing', 'not_supported', 'invalid_source']:
            task = self.task()
            failed = self.store.transition(task['task_id'], 'failed', {'error_code': code, 'error': 'D:\\private\\trace'})
            public = self.store.public_record(failed)
            with self.subTest(code=code):
                self.assertEqual(public['error_code'], code)
                self.assertTrue(public['error_message'])
                self.assertNotIn('D:\\private', public['error_message'])

    def test_changed_store_root_is_rejected_before_any_outside_write(self):
        upload = self.upload()
        outside = self.root.parent / ('outside_' + uuid.uuid4().hex[:8])
        outside.mkdir()
        native_resolve = Path.resolve
        def resolve(path, *args, **kwargs):
            actual = native_resolve(path, *args, **kwargs)
            return outside if actual == self.root else actual
        with patch.object(Path, 'resolve', resolve):
            try:
                self.store.read_source(upload['upload_id'])
            except BaseException as error:
                outcome = error
            else:
                outcome = None
        self.assertIsInstance(outcome, ValueError)
        self.assertEqual(list(outside.iterdir()), [])

    def test_ready_registration_and_event_rollback_together(self):
        task = self.indexing()
        manifest = self.manifest(task)
        with sqlite3.connect(self.root / 'library.sqlite3') as database:
            database.execute("CREATE TRIGGER reject_ready_update BEFORE UPDATE ON tasks BEGIN SELECT RAISE(ABORT,'synthetic ready failure'); END")
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.register_book(task['task_id'], manifest)
        with sqlite3.connect(self.root / 'library.sqlite3') as database:
            self.assertEqual(database.execute('SELECT COUNT(*) FROM books').fetchone()[0], 0)
        restored = self.store.get_task(task['task_id'])
        self.assertEqual(restored['stage'], 'indexing')
        self.assertEqual([event['stage'] for event in restored['events']], ['queued', 'parsing', 'normalizing', 'indexing'])

    def test_multiple_store_instances_keep_all_queued_tasks(self):
        upload = self.upload()
        def create(number):
            return self.Store(self.root).create_task(upload['upload_id'], 'Book ' + str(number))
        with ThreadPoolExecutor(max_workers=4) as workers:
            created = list(workers.map(create, range(8)))
        self.assertEqual(len({task['task_id'] for task in created}), 8)
        self.assertEqual(len(self.store.list_tasks()), 8)
        self.assertTrue(all(len(task['events']) == 1 for task in self.store.list_tasks()))

    def test_uuid_collision_never_overwrites_an_original_upload(self):
        from types import SimpleNamespace
        upload = self.upload()
        with patch('localmm_rag.library_store.uuid.uuid4', return_value=SimpleNamespace(hex=upload['upload_id'])):
            with self.assertRaises(FileExistsError):
                self.upload(content=b'different original')
        self.assertEqual(self.store.read_source(upload['upload_id']), b'%PDF-1.4\nAuthored synthetic fixture, no model invocation.\n')

    def test_indices_must_bind_the_actual_corpus(self):
        task = self.indexing()
        manifest = self.manifest(task)
        dense_path = Path(task['attempt_root']) / manifest['artifacts']['dense_manifest']['path']
        dense = json.loads(dense_path.read_text())
        dense['source_sha256'] = '0' * 64
        self.refresh_artifact(task, manifest, 'dense_manifest', json.dumps(dense).encode())
        with self.assertRaises(ValueError):
            self.store.register_book(task['task_id'], manifest)

    def test_unadapted_text_upload_cannot_claim_pdf_ready(self):
        task = self.indexing('sample.txt')
        manifest = self.manifest(task)
        with self.assertRaises(ValueError):
            self.store.register_book(task['task_id'], manifest)

    def test_book_version_is_immutable_across_other_tasks(self):
        first = self.indexing()
        book = self.store.register_book(first['task_id'], self.manifest(first))
        second = self.indexing()
        with self.assertRaises(ValueError):
            self.store.register_book(second['task_id'], self.manifest(second))
        self.assertEqual(self.store.get_task(first['task_id'])['stage'], 'ready')
        self.assertEqual(Path(book['source_path']).read_bytes(), self.store.read_source(first['upload_id']))

    def test_user_ids_cannot_be_paths(self):
        for ident in ['../outside', 'C:\\private', 'not-an-id']:
            with self.subTest(ident=ident), self.assertRaises(ValueError):
                self.store.get_task(ident)


if __name__ == '__main__':
    unittest.main()
