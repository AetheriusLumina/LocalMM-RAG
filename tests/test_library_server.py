"""HTTP integration uses real handlers with substituted inference boundaries."""
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from localmm_rag import server


class LibraryServerTests(unittest.TestCase):
    def setUp(self):
        self.lock = __import__('threading').Lock()
        self.engine = SimpleNamespace(chat=Mock(return_value={'answer': 'legacy'}), assets={})
        self.catalog = SimpleNamespace(resolve=Mock(side_effect=lambda value: value))
        self.api = SimpleNamespace(store=SimpleNamespace(max_upload_bytes=16),
                                   dispatch=Mock(return_value=(201, {'upload': {'upload_id': 'a'*32}})))
        self.selected = SimpleNamespace(chat=Mock(return_value={'answer': 'selected'}))
        self.books = SimpleNamespace(resolve=Mock(return_value=self.selected), asset=Mock(return_value=None))

    def handler(self, method, path, body=b'', headers=None):
        factory = getattr(server, 'make_handler', None)
        self.assertTrue(callable(factory), 'Missing HTTP integration handler')
        cls = factory(self.engine, self.lock, self.catalog, library_api=self.api, book_runtime=self.books)
        handler = object.__new__(cls)
        handler.path, handler.command = path, method
        handler.headers = {'Content-Length': str(len(body)), 'Content-Type': 'application/json', **(headers or {})}
        handler.rfile, handler.wfile = io.BytesIO(body), io.BytesIO()
        handler.json_response = Mock()
        handler.log_error = Mock()
        return handler

    def dispatch(self, method, path, payload=None, headers=None):
        body = json.dumps(payload).encode() if payload is not None else b''
        handler = self.handler(method, path, body, headers)
        getattr(handler, 'do_' + method)()
        return handler

    def test_selected_scope_reaches_only_resolved_engine_inside_gpu_lock(self):
        selections = [{'book_id': 'book_a', 'version': 'v1'}]
        def resolve(value):
            self.assertTrue(self.lock.locked())
            self.assertEqual(value, selections)
            return self.selected
        self.books.resolve.side_effect = resolve
        handler = self.dispatch('POST', '/chat', {'query': 'question', 'allow_codex': False,
                                                 'book_selections': selections})
        handler.json_response.assert_called_once_with(200, {'answer': 'selected'})
        self.engine.chat.assert_not_called()
        self.catalog.resolve.assert_not_called()
        self.assertFalse(self.lock.locked())

    def test_empty_scope_keeps_legacy_engine(self):
        self.books.resolve.return_value = self.engine
        handler = self.dispatch('POST', '/chat', {'query': 'question', 'allow_codex': False})
        self.books.resolve.assert_called_once_with([])
        self.engine.chat.assert_called_once()
        handler.json_response.assert_called_once_with(200, {'answer': 'legacy'})

    def test_invalid_or_missing_book_never_runs_inference(self):
        handler = self.dispatch('POST', '/chat', {'query': 'question', 'book_selections': [
            {'book_id': '../source', 'version': 'v1'}]})
        self.assertEqual(handler.json_response.call_args.args[0], 400)
        self.books.resolve.assert_not_called()
        self.books.resolve.side_effect = KeyError('PRIVATE book path')
        handler = self.dispatch('POST', '/chat', {'query': 'question', 'allow_codex': False,
            'book_selections': [{'book_id': 'book_a', 'version': 'v1'}]})
        self.assertEqual(handler.json_response.call_args.args[0], 409)
        self.assertNotIn('PRIVATE', str(handler.json_response.call_args))
        self.selected.chat.assert_not_called()
        self.assertFalse(self.lock.locked())

    def test_upload_is_bounded_before_body_read_and_origin_rejected(self):
        for headers in [{'Content-Length': '17'}, {'Origin': 'http://foreign'},
                        {'Transfer-Encoding': 'chunked'}, {'Content-Length': '-1'}]:
            with self.subTest(headers=headers):
                handler = self.handler('POST', '/library/uploads?filename=x.pdf', b'abc', headers)
                handler.rfile = Mock()
                handler.do_POST()
                handler.rfile.read.assert_not_called()
                self.assertIn(handler.json_response.call_args.args[0], (400, 403, 413))
        self.api.dispatch.assert_not_called()

    def test_complete_upload_is_forwarded_without_path_translation(self):
        handler = self.handler('POST', '/library/uploads?filename=x.pdf', b'abc',
                               {'Content-Type': 'application/octet-stream'})
        handler.do_POST()
        self.api.dispatch.assert_called_once_with('POST', '/library/uploads?filename=x.pdf', b'abc',
                                                  'application/octet-stream', None)
        handler.json_response.assert_called_once_with(201, {'upload': {'upload_id': 'a'*32}})

    def test_truncated_upload_is_never_saved(self):
        handler = self.handler('POST', '/library/uploads?filename=x.pdf', b'a', {'Content-Length': '3'})
        handler.do_POST()
        self.api.dispatch.assert_not_called()
        self.assertEqual(handler.json_response.call_args.args[0], 400)

    def test_get_library_and_limits_are_separate_read_only_routes(self):
        handler = self.dispatch('GET', '/library')
        self.api.dispatch.assert_called_once_with('GET', '/library', origin=None)
        with patch('localmm_rag.server.collect_service_limits', return_value={'services': []}) as read:
            handler = self.dispatch('GET', '/service-limits')
        read.assert_called_once()
        handler.json_response.assert_called_once_with(200, {'services': []})
        self.engine.chat.assert_not_called()

    def test_source_route_is_bound_to_book_and_version_and_never_accepts_paths(self):
        handler = self.dispatch('GET', '/library/sources/../v1/source.pdf')
        self.assertEqual(handler.json_response.call_args.args[0], 400)
        self.books.source_pdf = Mock(side_effect=KeyError('PRIVATE missing source'))
        handler = self.dispatch('GET', '/library/sources/book_a/v1/source.pdf')
        self.books.source_pdf.assert_called_once_with(book_id='book_a', version='v1')
        self.assertEqual(handler.json_response.call_args.args[0], 404)
        self.assertNotIn('PRIVATE', str(handler.json_response.call_args))

    def test_native_original_download_uses_the_real_document_media_type(self):
        for kind,media in (('docx','application/vnd.openxmlformats-officedocument.wordprocessingml.document'),('md','text/markdown; charset=utf-8')):
            with self.subTest(kind=kind):
                self.books.source_original=Mock(return_value=(Path('owned.'+kind),'a'*64,kind))
                handler=self.handler('GET','/library/sources/book_a/v1/source.original')
                handler.binary_response=Mock()
                with patch('localmm_rag.server.checked_asset_bytes',return_value=b'owned original'):handler.do_GET()
                self.assertEqual(handler.binary_response.call_args.args[1],media)

    def test_ingestion_busy_lock_prevents_chat_inference(self):
        with self.lock:
            handler = self.dispatch('POST', '/chat', {'query': 'question', 'allow_codex': False})
        self.assertEqual(handler.json_response.call_args.args[0], 503)
        self.books.resolve.assert_not_called()
        self.selected.chat.assert_not_called()

    def test_oversized_chat_and_ambiguous_json_never_run_inference(self):
        handler = self.handler('POST', '/chat', b'', {'Content-Length': '65537'})
        handler.rfile = Mock()
        handler.do_POST()
        handler.rfile.read.assert_not_called()
        self.assertEqual(handler.json_response.call_args.args[0], 400)
        for raw in (b'{"query":"a","query":"b"}', b'{"query":"a","unused":NaN}'):
            handler = self.handler('POST', '/chat', raw)
            handler.do_POST()
            self.assertEqual(handler.json_response.call_args.args[0], 400)
        self.engine.chat.assert_not_called()


if __name__ == '__main__': unittest.main()
