"""Library dispatch contract: actual SQLite store, authored bytes, no servers."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import quote
import uuid

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / 'src'))
ARTIFACTS = Path(os.environ.get('LOCALMM_API_TEST_ARTIFACTS') or BACKEND / '.test-artifacts/library-http')


def owned_pdf():
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] /Contents 4 0 R >>',
        b'<< /Length 0 >>\nstream\n\nendstream']
    data = bytearray(b'%PDF-1.4\n'); offsets = [0]
    for n, obj in enumerate(objects, 1):
        offsets.append(len(data)); data.extend(f'{n} 0 obj\n'.encode() + obj + b'\nendobj\n')
    xref = len(data); data.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
    for off in offsets[1:]: data.extend(f'{off:010d} 00000 n \n'.encode())
    data.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(data)


class LibraryHTTPTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((BACKEND / 'src/localmm_rag/library_http.py').is_file(), 'Library HTTP dispatch is not implemented')
        from localmm_rag.library_http import LibraryAPI
        from localmm_rag.library_store import LibraryStore
        self.root = ARTIFACTS / (self._testMethodName[5:23] + '_' + uuid.uuid4().hex[:8])
        self.root.mkdir(parents=True, exist_ok=False)
        self.store = LibraryStore(self.root / 'store', max_upload_bytes=4096)
        self.runtime = type('Runtime', (), {})(); self.runtime.store = self.store
        self.enqueued = []; self.runtime.enqueue = self.enqueued.append
        self.api = LibraryAPI(self.runtime)

    def dispatch(self, method, path, data=None, body=None, **kwargs):
        if body is None: body = b'' if data is None else json.dumps(data, ensure_ascii=False).encode('utf-8')
        status, payload = self.api.dispatch(method, path, body=body, **kwargs)
        self.assertIs(type(status), int); self.assertIsInstance(payload, dict)
        with (self.root / 'dispatch.jsonl').open('a', encoding='utf-8') as stream:
            request_body = {'base64': base64.b64encode(body).decode('ascii')} if type(body) is bytes else {
                'type': type(body).__name__, 'value': body}
            stream.write(json.dumps({'method': method, 'path': path, 'request_body': request_body,
                'content_type': kwargs.get('content_type', 'application/json'), 'origin': kwargs.get('origin'),
                'status': status, 'payload': payload}, ensure_ascii=False) + '\n')
        return status, payload

    def upload(self, filename='Owned.PDF'):
        status, result = self.dispatch('POST', '/library/uploads?filename=' + quote(filename, safe=''),
            body=owned_pdf(), content_type='application/octet-stream')
        self.assertEqual(status, 201)
        return result['upload']

    def task(self):
        upload = self.upload()
        status, result = self.dispatch('POST', '/library/tasks', {'upload_id': upload['upload_id'], 'title': 'Owned title'})
        self.assertEqual(status, 202)
        return result['task']

    def test_upload_is_public_only_and_bytes_are_exact(self):
        upload = self.upload('自制资料.PDF')
        self.assertEqual(set(upload), {'upload_id', 'filename', 'extension', 'bytes', 'sha256'})
        self.assertEqual(upload['filename'], '自制资料.PDF'); self.assertEqual(upload['extension'], 'pdf')
        self.assertEqual(self.store.read_source(upload['upload_id']), owned_pdf())
        self.assertEqual(self.enqueued, [])

    def test_library_lists_public_tasks_and_only_adapted_pdf_limit(self):
        task = self.task()
        status, result = self.dispatch('GET', '/library', content_type='')
        self.assertEqual(status, 200); self.assertEqual(result['books'], [])
        self.assertEqual(result['tasks'][0]['task_id'], task['task_id'])
        self.assertEqual(result['limits']['supported_extensions'], ['pdf'])
        self.assertEqual(result['limits']['max_upload_bytes'], self.store.max_upload_bytes)
        self.assertNotIn('source_path', json.dumps(result)); self.assertNotIn('attempt_root', json.dumps(result))
        self.assertNotIn('events', result['tasks'][0])

    def test_storage_can_accept_other_allowed_original_without_claiming_ready_support(self):
        status, result = self.dispatch('POST', '/library/uploads?filename=owned.md',
            body=b'# Owned\nAuthored fact.\n', content_type='application/octet-stream')
        self.assertEqual(status, 201); self.assertEqual(result['upload']['extension'], 'md')
        self.assertEqual(self.dispatch('GET', '/library')[1]['limits']['supported_extensions'], ['pdf'])

    def test_task_create_defaults_and_enqueue_once(self):
        task = self.task()
        self.assertEqual(task['stage'], 'queued'); self.assertEqual(self.enqueued, [task['task_id']])
        internal = self.store.get_task(task['task_id'])
        self.assertEqual((internal['library_id'], internal['tier']), ('default', 'auto'))
        status, result = self.dispatch('GET', '/library/tasks/' + task['task_id'])
        self.assertEqual(status, 200); self.assertEqual(result['task'], self.store.public_record(internal))
        self.assertEqual(self.enqueued, [task['task_id']])

    def test_ready_reuse_does_not_enqueue_or_restart(self):
        task = self.task(); internal = self.store.get_task(task['task_id']); self.enqueued.clear()
        internal.update(stage='ready', book_id='owned', version='v1')
        # No synthetic fixture is registered as a real ready book: fake only the
        # store's already-verified ready reuse return at this business boundary.
        with patch.object(self.store, 'create_task', return_value=internal):
            status, result = self.dispatch('POST', '/library/tasks', {'upload_id': task['upload_id'], 'title': 'Reuse'})
        self.assertEqual(status, 200); self.assertEqual(result['task']['stage'], 'ready'); self.assertEqual(self.enqueued, [])

    def test_books_are_real_ready_only_even_at_fake_store_boundary(self):
        base = {'kind': 'book', 'book_id': 'owned', 'version': 'v1', 'title': 'Owned', 'library_id': 'default',
            'status': 'ready', 'source_sha256': 'a' * 64, 'source_kind': 'pdf', 'locator_kind': 'pdf_page',
            'simulated': False, 'book_root': 'D:/private/owned', 'manifest': {'private': True}}
        records = [base, {**base, 'book_id': 'sim', 'simulated': True}, {**base, 'book_id': 'failed', 'status': 'failed'},
            {key: value for key, value in {**base, 'book_id': 'unknown'}.items() if key != 'simulated'}]
        with patch.object(self.store, 'list_books', return_value=records):
            status, result = self.dispatch('GET', '/library')
        self.assertEqual(status, 200); self.assertEqual([b['book_id'] for b in result['books']], ['owned'])
        self.assertNotIn('D:/private', json.dumps(result)); self.assertNotIn('manifest', result['books'][0])

    def test_failed_task_retry_creates_new_task_and_keeps_old(self):
        task = self.task()
        self.store.transition(task['task_id'], 'failed', {'error_code': 'parse_failed', 'error': 'D:/private/raw'})
        status, result = self.dispatch('POST', '/library/tasks/' + task['task_id'] + '/retry', {})
        self.assertEqual(status, 202); retry = result['task']
        self.assertNotEqual(retry['task_id'], task['task_id']); self.assertEqual(retry['attempt'], 2)
        self.assertEqual(retry['parent_task_id'], task['task_id']); self.assertEqual(self.enqueued[-1], retry['task_id'])
        status, previous = self.dispatch('GET', '/library/tasks/' + task['task_id'])
        self.assertEqual(previous['task']['stage'], 'failed'); self.assertNotIn('D:/private', json.dumps(previous))

    def test_active_retry_is_conflict_and_does_not_enqueue(self):
        task = self.task(); count = len(self.enqueued)
        status, error = self.dispatch('POST', '/library/tasks/' + task['task_id'] + '/retry', {})
        self.assertEqual(status, 409); self.assertEqual(len(self.enqueued), count)
        self.assertEqual(set(error), {'error_code', 'error'})

    def test_changed_original_is_conflict_with_stable_error(self):
        upload = self.upload(); verified = self.store.verify_upload(upload['upload_id'])
        Path(verified['source_path']).write_bytes(b'changed uploaded identity')
        status, error = self.dispatch('POST', '/library/tasks', {'upload_id': upload['upload_id'], 'title': 'Changed'})
        self.assertEqual(status, 409); self.assertEqual(self.enqueued, [])
        self.assertNotIn(str(self.root), json.dumps(error)); self.assertEqual(self.store.list_tasks(), [])

    def test_missing_valid_identifiers_are_404(self):
        missing = '0' * 32
        for method, path, data in [('GET', '/library/tasks/' + missing, None),
            ('POST', '/library/tasks/' + missing + '/retry', {}),
            ('POST', '/library/tasks', {'upload_id': missing, 'title': 'Owned'})]:
            with self.subTest(path=path): self.assertEqual(self.dispatch(method, path, data)[0], 404)

    def test_origin_is_rejected_before_store_access_for_reads_and_writes(self):
        with patch.object(self.store, 'list_tasks') as reads, patch.object(self.store, 'save_upload') as writes:
            for method, path in [('GET', '/library'), ('POST', '/library/uploads?filename=x.pdf')]:
                for origin in ['', 'null', 'https://example.invalid']:
                    with self.subTest(method=method, origin=origin):
                        self.assertEqual(self.dispatch(method, path, body=b'x', origin=origin)[0], 400)
            reads.assert_not_called(); writes.assert_not_called()

    def test_upload_media_size_empty_and_extension_errors_are_specific(self):
        cases = [('a.pdf', b'x', 'application/json', 415), ('a.exe', b'x', 'application/octet-stream', 415),
            ('a.pdf', b'', 'application/octet-stream', 400), ('a.pdf', b'x' * (self.store.max_upload_bytes + 1), 'application/octet-stream', 413)]
        for filename, body, content_type, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(self.dispatch('POST', '/library/uploads?filename=' + filename, body=body, content_type=content_type)[0], expected)
        self.assertEqual(list((self.store.root / 'uploads').iterdir()), [])

    def test_upload_filename_query_rejects_paths_duplicates_and_unknown_fields(self):
        for query in ['', 'filename=', 'filename=..%2Foutside.pdf', 'filename=C%3A%5Coutside.pdf', 'filename=NUL.pdf',
            'filename=a.pdf&filename=b.pdf', 'filename=a.pdf&path=private', 'filename=%ZZ.pdf', 'filename=%FF.pdf', 'filename=a.pdf%00']:
            with self.subTest(query=query):
                self.assertEqual(self.dispatch('POST', '/library/uploads?' + query, body=b'x', content_type='application/octet-stream')[0], 400)
        self.assertEqual(list((self.store.root / 'uploads').iterdir()), [])

    def test_json_is_strict_object_without_duplicate_keys_or_nonfinite_constants(self):
        for body in [b'', b'[]', b'null', b'{bad', b'{"title":"one","title":"two"}', b'{"title":NaN}', b'\xff']:
            with self.subTest(body=body): self.assertEqual(self.dispatch('POST', '/library/tasks', body=body)[0], 400)
        self.assertEqual(self.dispatch('POST', '/library/tasks', body=b'{}', content_type='text/plain')[0], 415)
        self.assertEqual(self.dispatch('POST', '/library/tasks', body=b' ' * 32769)[0], 413)
        self.assertEqual(self.enqueued, [])

    def test_task_fields_are_whitelisted_and_typed_before_store_mutation(self):
        upload = self.upload(); good = {'upload_id': upload['upload_id'], 'title': 'Owned'}
        cases = [{}, {**good, 'source_path': 'D:/private'}, {**good, 'stage': 'ready'}, {**good, 'upload_id': '../private'},
            {**good, 'title': True}, {**good, 'title': ''}, {**good, 'title': 'x' * 201}, {**good, 'title': 'bad\nline'},
            {**good, 'library_id': '../private'}, {**good, 'library_id': 'CON'}, {**good, 'tier': 'invented'}, {**good, 'tier': None}]
        for data in cases:
            with self.subTest(data=data): self.assertEqual(self.dispatch('POST', '/library/tasks', data)[0], 400)
        self.assertEqual(self.store.list_tasks(), []); self.assertEqual(self.enqueued, [])

    def test_retry_requires_exact_empty_object(self):
        task = self.task()
        for body in [b'', b'[]', b'{"stage":"queued"}', b'{"path":"private"}']:
            with self.subTest(body=body):
                self.assertEqual(self.dispatch('POST', '/library/tasks/' + task['task_id'] + '/retry', body=body)[0], 400)
        self.assertEqual(len(self.store.list_tasks()), 1)

    def test_paths_queries_methods_and_body_shapes_do_not_expand_routes(self):
        for method, path, expected in [('GET', 'http://example.invalid/library', 400), ('GET', '/library?path=private', 400),
            ('GET', '/library/tasks/not-id', 400), ('GET', '/library/tasks/%2e%2e', 400),
            ('POST', '/library/tasks?path=private', 400), ('GET', '/library/source/owned', 404),
            ('GET', '/service-limits', 404), ('DELETE', '/library', 404)]:
            with self.subTest(path=path): self.assertEqual(self.dispatch(method, path)[0], expected)
        self.assertEqual(self.dispatch('GET', '/library', body=b'{}')[0], 400)
        self.assertEqual(self.dispatch('POST', '/library/tasks', body='not bytes')[0], 400)

    def test_unexpected_store_and_enqueue_errors_never_echo_raw_exception(self):
        with patch.object(self.store, 'list_tasks', side_effect=RuntimeError('D:/private/api-secret')):
            status, error = self.dispatch('GET', '/library')
        self.assertEqual(status, 500); self.assertEqual(set(error), {'error_code', 'error'})
        self.assertNotIn('api-secret', json.dumps(error)); self.assertNotIn('D:/private', json.dumps(error))
        upload = self.upload()
        with patch.object(self.runtime, 'enqueue', side_effect=RuntimeError('D:/private/queue-secret')):
            status, error = self.dispatch('POST', '/library/tasks', {'upload_id': upload['upload_id'], 'title': 'Owned'})
        self.assertEqual(status, 500); self.assertNotIn('queue-secret', json.dumps(error))
        self.assertEqual(len(self.store.list_tasks()), 1)
        self.assertEqual(self.store.list_tasks()[0]['stage'], 'queued')


if __name__ == '__main__': unittest.main()
