"""Owner/session binding against actual SQLite and retained authored originals."""
import json
import hashlib
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
import uuid
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / 'src'))
from localmm_rag.temporary_documents import TemporaryDocuments, validate_document_ids, _ContextStore

ROOT = Path(os.environ.get('LOCALMM_TEMP_TEST_ARTIFACTS', str(BACKEND / '.test-artifacts/temporary-documents')))
WORKSPACE = BACKEND if (BACKEND/'deploy').is_dir() else BACKEND.parents[2]
OWNER = '11111111-1111-4111-8111-111111111111'
OTHER = '22222222-2222-4222-8222-222222222222'
CONVERSATION = '33333333-3333-4333-8333-333333333333'
NEXT = '44444444-4444-4444-8444-444444444444'

class TemporaryDocumentTests(unittest.TestCase):
    def setUp(self):
        # Keep nested task paths usable on Windows, including in a long checkout.
        self.root = ROOT / (self._testMethodName[:24] + '_' + uuid.uuid4().hex[:8])
        self.documents = TemporaryDocuments(self.root, WORKSPACE, threading.Lock())
        self.documents.worker.enqueue = lambda _: None

    def upload(self):
        return self.documents.upload(OWNER, 'lesson.md', b'# Owned lesson\nCondition A is required.\n')

    def ready(self, item):
        original = self.documents.store.get_task
        def task(identifier):
            return {**original(identifier), 'stage': 'ready', 'book_id': 'owned', 'version': 'v1'}
        return patch.object(self.documents.store, 'get_task', side_effect=task)

    def test_upload_keeps_original_and_is_outside_the_main_library(self):
        item = self.upload()
        self.assertEqual(item['stage'], 'queued')
        self.assertEqual(item['source_scope'], 'temporary_document')
        self.assertNotIn('owner_id', item)
        self.assertNotIn('source_path', json.dumps(item))
        original = self.documents.store.list_tasks()[0]
        source = self.documents.store.verify_upload(original['upload_id'])
        self.assertEqual(Path(source['source_path']).read_bytes(), b'# Owned lesson\nCondition A is required.\n')
        self.assertTrue(Path(source['source_path']).is_relative_to(self.root))
        self.assertFalse(self.documents.store.list_books())

    def test_another_owner_cannot_read_or_bind_registered_id(self):
        item = self.upload()
        with self.assertRaises(KeyError): self.documents.state(OTHER, item['id'])
        with self.ready(item):
            with self.assertRaises(KeyError): self.documents.bind(OTHER, NEXT, [item['id']])

    def test_ready_dedup_is_limited_to_the_same_owner(self):
        content = b'# Owned lesson\nCondition A is required.\n'
        self.upload()
        store = self.documents.store
        task = store.list_tasks()[0]
        book = {'simulated': False, 'library_id': task['library_id'], 'source_sha256': task['source_sha256'],
                'task_id': task['task_id'], 'manifest': {}}
        # Seed a ready record. Parsing/manifest validation is covered separately.
        with store._db(write=True) as db:
            db.execute('INSERT INTO books VALUES(?,?,?)', ('owned', 'v1', json.dumps(book)))
            db.execute('UPDATE tasks SET record=? WHERE task_id=?',
                       (json.dumps({**task, 'stage': 'ready'}), task['task_id']))
        with patch.object(store, '_validate_manifest'):
            self.assertEqual(self.documents.upload(OTHER, 'lesson.md', content)['stage'], 'queued')
            self.assertEqual(self.documents.upload(OWNER, 'renamed.md', content)['stage'], 'ready')
        self.assertEqual(len(store.list_tasks()), 2)

    def test_unready_document_does_not_bind_the_conversation(self):
        item = self.upload()
        with self.assertRaises(ValueError): self.documents.bind(OWNER, CONVERSATION, [item['id']])
        with self.ready(item):
            rows = self.documents.bind(OWNER, NEXT, [item['id']])
            self.assertEqual(rows[0]['conversation_id'], NEXT)

    def test_first_binding_is_idempotent_but_another_session_is_refused(self):
        item = self.upload()
        with self.ready(item):
            self.documents.bind(OWNER, CONVERSATION, [item['id']])
            self.documents.bind(OWNER, CONVERSATION, [item['id']])
            with self.assertRaises(ValueError): self.documents.bind(OWNER, NEXT, [item['id']])
        self.assertEqual(self.documents.state(OWNER, item['id'])['id'], item['id'])

    def test_batch_binding_is_atomic_on_an_unknown_later_document(self):
        item = self.upload()
        with self.ready(item):
            with self.assertRaises(KeyError): self.documents.bind(OWNER, CONVERSATION, [item['id'], 'f' * 32])
            self.documents.bind(OWNER, NEXT, [item['id']])

    def test_invalid_ids_and_unsupported_formats_fail_before_persistence(self):
        for ids in (['../wrong'], ['a' * 32] * 2, ['a' * 32, 'b' * 32, 'c' * 32, 'd' * 32]):
            with self.assertRaises(ValueError): validate_document_ids(ids)
        self.assertEqual(validate_document_ids(None), [])
        with self.assertRaises(ValueError): self.documents.upload(OWNER, 'measurements.csv', b'a,b\n1,2')
        self.assertEqual(self.documents.store.list_tasks(), [])

    def test_owner_identity_cannot_be_selected_from_a_filename_or_non_uuid(self):
        with self.assertRaises(ValueError): self.documents.upload('owner', 'lesson.md', b'owned')
        with self.assertRaises(ValueError): self.documents.upload(OWNER, '../lesson.md', b'owned')

    def test_invalid_textbook_selection_does_not_bind_a_document_first(self):
        item = self.upload()
        self.documents.book_runtime = object()
        with self.ready(item):
            with self.assertRaises(ValueError): self.documents.create_context(OWNER, CONVERSATION, [item['id']], 'invalid')
            self.documents.bind(OWNER, NEXT, [item['id']])

    def test_context_source_view_is_owner_bound_after_a_server_restart(self):
        item = self.upload()
        self.documents.book_runtime = SimpleNamespace(legacy_engine=SimpleNamespace(work_root=self.root),
            index_factory=lambda *a, **k: None, _query_caches={})
        with self.ready(item):
            identifier, _ = self.documents.create_context(OWNER, CONVERSATION, [item['id']], [])
            self.documents.views.clear()
            self.assertIsNotNone(self.documents.context_runtime(OWNER, identifier))
            with self.assertRaises(KeyError): self.documents.context_runtime(OTHER, identifier)

    def test_context_does_not_inherit_unselected_legacy_asset_shortcut(self):
        item = self.upload()
        path = self.root / 'unselected.png';path.write_bytes(b'owned but not selected')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        legacy = SimpleNamespace(work_root=self.root, assets={digest:path})
        self.documents.book_runtime = SimpleNamespace(legacy_engine=legacy,index_factory=lambda *a,**k:None,_query_caches={})
        with self.ready(item):
            _, runtime = self.documents.create_context(OWNER, CONVERSATION, [item['id']], [])
            # No verified version is available in this authored source view.
            # It must fail instead of borrowing an unselected legacy image.
            with self.assertRaises(ValueError): runtime.asset(digest)
        self.assertEqual(legacy.assets,{digest:path})

    def test_same_session_and_sources_reuse_the_view_instead_of_loading_each_turn(self):
        item = self.upload()
        self.documents.book_runtime = SimpleNamespace(legacy_engine=SimpleNamespace(work_root=self.root,assets={}),
            index_factory=lambda *a,**k:None,_query_caches={})
        with self.ready(item):
            first, one = self.documents.create_context(OWNER, CONVERSATION, [item['id']], [])
            second, two = self.documents.create_context(OWNER, CONVERSATION, [item['id']], [])
        self.assertEqual(first,second)
        self.assertIs(one,two)
        self.assertEqual(len(self.documents.views),1)

    def test_view_preserves_selected_order_and_labels_a_renamed_upload_correctly(self):
        books=[{'book_id':'beta','version':'v1','title':'Beta'}, {'book_id':'alpha','version':'v1','title':'Alpha'}]
        source={'book_id':'doc','version':'v1','title':'old-name.md','source_sha256':'a'*64}
        service=SimpleNamespace(bind=lambda *a:[{'book_id':'doc','version':'v1','id':'b'*32,'filename':'renamed.md'}],
            book_runtime=SimpleNamespace(store=SimpleNamespace(list_books=lambda:books)),
            store=SimpleNamespace(list_books=lambda:[source], get_book_version=lambda *_: source))
        view=_ContextStore(service,{'owner_id':OWNER,'conversation_id':CONVERSATION,'document_ids':['b'*32],
            'textbook_versions':[{'book_id':'alpha','version':'v1'},{'book_id':'beta','version':'v1'}]})
        rows=view.list_books()
        self.assertEqual([r['book_id'] for r in rows],['alpha','beta','doc'])
        self.assertEqual(rows[-1]['title'],'renamed.md')
        self.assertEqual(source['title'],'old-name.md')

    def test_unselected_temporary_book_corruption_does_not_block_owned_context(self):
        source = {'book_id': 'owned', 'version': 'v1', 'title': 'Owned lesson'}
        store = SimpleNamespace(list_books=lambda: self.fail('Must not validate unrelated private books'),
                                get_book_version=lambda book, version: source)
        service = SimpleNamespace(bind=lambda *_: [{'book_id': 'owned', 'version': 'v1', 'id': 'b'*32,
                                                  'filename': 'owned.md'}], store=store)
        view = _ContextStore(service, {'owner_id': OWNER, 'conversation_id': CONVERSATION,
                                      'document_ids': ['b'*32], 'textbook_versions': []})
        self.assertEqual(view.list_books()[0]['title'], 'owned.md')

    def test_single_source_view_stays_in_the_bound_context(self):
        textbook = {'book_id': 'alpha', 'version': 'v1', 'title': 'Alpha'}
        document = {'book_id': 'doc', 'version': 'v1', 'title': 'Original name'}
        rows = [{'book_id': 'doc', 'version': 'v1', 'id': 'b'*32, 'filename': 'lesson.md'}]
        with patch('test_temporary_documents._ContextStore.list_books', side_effect=AssertionError('Avoid listing books')):
            service = SimpleNamespace(bind=lambda *_: rows, store=SimpleNamespace(get_book_version=lambda *a: document),
                book_runtime=SimpleNamespace(store=SimpleNamespace(get_book_version=lambda *a: textbook)))
            view = _ContextStore(service, {'owner_id': OWNER, 'conversation_id': CONVERSATION,
                'document_ids': ['b'*32], 'textbook_versions': [textbook]})
            self.assertEqual(view.get_book_version('alpha', 'v1'), textbook)
            selected = view.get_book_version('doc', 'v1')
            self.assertEqual(selected['title'], 'lesson.md')
            self.assertEqual(selected['temporary_document_id'], 'b'*32)
            with self.assertRaises(KeyError):
                view.get_book_version('doc', 'v2')
            rows.clear()
            with self.assertRaises(KeyError):
                view.get_book_version('doc', 'v1')

if __name__ == '__main__': unittest.main()
