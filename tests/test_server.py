"""The HTTP adapter accepts only bounded, valid JSON questions."""
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.server import parse_question,serve


class ServerTests(unittest.TestCase):
    def test_conversation_payload_preserves_the_old_four_value_adapter(self):
        from localmm_rag import server
        self.assertTrue(hasattr(server,'parse_chat_payload'))
        import json
        context={'messages':[{'role':'user','content':'冷锋是什么？'},{'role':'assistant','content':'旧答'}],'omitted_messages':0}
        body=json.dumps({'query':'它为什么？','conversation':context}).encode('utf-8')
        self.assertEqual(server.parse_chat_payload(body)[4],context)
        self.assertEqual(len(server.parse_chat_request(body)),4)

    def test_bounded_unicode_context_survives_json_escaped_transport(self):
        import json
        from localmm_rag.server import parse_chat_payload
        context={'messages':[{'role':'user','content':'冷锋'},{'role':'assistant','content':'气'*5600}],'omitted_messages':0}
        body=json.dumps({'query':'它为什么？','conversation':context},ensure_ascii=True).encode('ascii')
        self.assertGreater(len(body),32768)
        self.assertEqual(parse_chat_payload(body)[4],context)
    def test_explicit_library_upload_cap_reaches_store_without_entering_pipeline_options(self):
        from contextlib import ExitStack
        import secrets, tempfile, uuid, json
        with ExitStack() as stack:
            private = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            (private/'operator.json').write_text(json.dumps(dict(owner=str(uuid.uuid4()),key=secrets.token_hex(32))),encoding='utf8')
            engine=SimpleNamespace(runtime_identity={},work_root=private)
            stack.enter_context(patch('localmm_rag.server.ThreadingHTTPServer'))
            store=stack.enter_context(patch('localmm_rag.library_store.LibraryStore'))
            runtime=stack.enter_context(patch('localmm_rag.library_runtime.LibraryRuntime'))
            stack.enter_context(patch('localmm_rag.library_http.LibraryAPI'))
            stack.enter_context(patch('localmm_rag.book_runtime.BookRuntime'))
            serve(engine,8770,library_root=Path('test-library'),library_max_upload_bytes=209715200)
        store.assert_called_once_with(Path('test-library'),supported_extensions={'pdf'},max_upload_bytes=209715200)
        self.assertNotIn('max_upload_bytes',runtime.call_args.kwargs)
    def test_serving_port_sets_asset_origin_and_trace_identity(self):
        engine=SimpleNamespace(runtime_identity={})
        # No real socket/model is needed to check the adapter's startup contract.
        with patch('localmm_rag.server.ThreadingHTTPServer'):
            serve(engine,8768)
        self.assertEqual(getattr(engine,'asset_base_url',None),'http://127.0.0.1:8768')
        self.assertEqual(engine.runtime_identity.get('http',{}).get('port'),8768)

    def test_quotes_and_newlines_survive_json_decoding(self):
        self.assertEqual(parse_question(b'{"query":"a\\\"b\\nc"}'),'a"b\nc')

    def test_empty_wrong_types_and_oversize_payloads_fail(self):
        for payload in [b'{}',b'{"query":7}',b'{"query":""}',b'[]',b'x'*32769]:
            with self.assertRaises(ValueError):parse_question(payload)
