"""Regression cases for the observed Ollama physical-batch input-limit failure."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from localmm_rag.indexing import embedding_payload, index_signature, api_json
from unittest.mock import patch
import io


class EmbeddingConfigurationTests(unittest.TestCase):
    def test_expired_request_budget_never_starts_another_http_call(self):
        with patch('localmm_rag.indexing.urlopen',side_effect=AssertionError('must not start HTTP')):
            with self.assertRaises(TimeoutError):api_json('http://127.0.0.1:9',deadline=0)

    def test_response_finishing_after_the_deadline_cannot_succeed(self):
        with patch('localmm_rag.indexing.time.monotonic',side_effect=[0,2]),patch('localmm_rag.indexing.urlopen',return_value=io.BytesIO(b'{}')):
            with self.assertRaises(TimeoutError):api_json('http://127.0.0.1:9',deadline=1)
    def test_full_document_request_has_both_limits_and_no_truncation(self):
        payload = embedding_payload(["完整的公式与表格正文"], "bge-m3")
        self.assertIsInstance(payload, dict)
        self.assertEqual(payload["options"], {"num_ctx":8192,"num_batch":8192})
        self.assertIs(payload["truncate"], False)
        self.assertEqual(payload["input"], ["完整的公式与表格正文"])

    def test_invalid_or_empty_inputs_are_rejected_before_http(self):
        with self.assertRaises(ValueError):
            embedding_payload([""], "bge-m3")
        with self.assertRaises(ValueError):
            embedding_payload(["text"], "bge-m3", 0, 8192)

    def test_changed_batch_limit_cannot_reuse_checkpoint_identity(self):
        self.assertNotEqual(index_signature("source","model",["a"],8192,2048),
                            index_signature("source","model",["a"],8192,8192))

    def test_changed_context_cannot_reuse_checkpoint_identity(self):
        self.assertNotEqual(index_signature("source","model",["a"],4096,8192),
                            index_signature("source","model",["a"],8192,8192))

    def test_changed_source_model_or_id_order_invalidates_identity(self):
        expected = index_signature("source","model",["a","b"],8192,8192)
        self.assertIsInstance(expected,str)
        for source,model,ids in [("changed","model",["a","b"]),("source","other",["a","b"]),("source","model",["b","a"])]:
            self.assertNotEqual(expected,index_signature(source,model,ids,8192,8192))


if __name__ == "__main__":
    unittest.main()
