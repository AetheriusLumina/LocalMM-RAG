"""Document IDs travel through the existing Dify envelope; never raw paths."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / 'src'))
from localmm_rag.server import parse_chat_envelope

class TemporaryTransportTests(unittest.TestCase):
    def test_backend_rejects_forged_or_excess_document_id_payloads(self):
        for value in ('D:/private/lesson.pdf', ['a' * 32] * 2, ['a' * 32] * 4):
            with self.assertRaises(ValueError):
                parse_chat_envelope(json.dumps({'query': 'Explain this lesson', 'temporary_document_ids': value}).encode())

    def test_dify_encoder_transports_only_bounded_opaque_ids(self):
        builder = BACKEND / 'build_user_chatflow.py'
        if not builder.is_file():
            # The local GitHub repository places the workflow builder under deploy.
            builder = BACKEND / 'deploy/dify/build_user_chatflow.py'
        spec = importlib.util.spec_from_file_location('temporary_dsl_builder', builder)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        scope = {}; exec(module.ENCODE, scope)
        result = scope['main']('Explain this lesson', temporary_document_ids_json=json.dumps(['a' * 32]))
        self.assertEqual(json.loads(result['payload'])['temporary_document_ids'], ['a' * 32])
        with self.assertRaises(ValueError): scope['main']('Question', temporary_document_ids_json='["../source.pdf"]')

if __name__ == '__main__': unittest.main()
