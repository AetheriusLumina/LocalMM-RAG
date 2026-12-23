"""Temporary source categories must survive to model input and visible links."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from localmm_rag.book_runtime import CompositeIndex
from localmm_rag.evidence import evidence_bundle
from localmm_rag.engine import RagEngine, ANSWER_SYSTEM
from localmm_rag.public_chat import public_eligible

class TemporaryScopeTests(unittest.TestCase):
    def setUp(self):
        self.profile = {'book_id': 'owned', 'version': 'v1', 'book_ref': 'owned@v1',
            'title': 'Owned lesson', 'source_sha256': 'a' * 64, 'pdf_sha256': 'b' * 64,
            'source_kind': 'md', 'locator_kind': 'rendered_pdf_candidates',
            'source_scope': 'temporary_document', 'temporary_document_id': 'c' * 32,
            'manifest': {'artifacts': {}}}
        self.chunk = {'book_id': 'owned', 'chunk_id': 'paragraph1', 'semantic_text': 'Condition A is required.',
            'pdf_page_start': 1, 'pdf_page_end': 2, 'candidate_pdf_pages': [1, 2],
            'locator_status': 'candidate_only', 'native_ast_pointers': ['/blocks/0']}

    def test_body_and_candidate_pages_are_unchanged_while_scope_reaches_E(self):
        local = SimpleNamespace(chunks={'paragraph1': self.chunk}, source_sha='d' * 64, manifest={})
        combined = CompositeIndex([(self.profile, local)])
        evidence = evidence_bundle(combined.chunks.values())[0]
        self.assertEqual(evidence.get('source_scope'), 'temporary_document')
        self.assertEqual(evidence.get('temporary_document_id'), 'c' * 32)
        self.assertEqual(evidence['text'], self.chunk['semantic_text'])
        self.assertEqual(evidence['candidate_pdf_pages'], [1, 2])

    def test_visible_source_marks_temporary_and_retains_candidate_warning(self):
        engine = RagEngine.__new__(RagEngine)
        engine.book_profiles = {'owned@v1': self.profile}
        evidence = {'id': 'E1', 'book_id': 'owned', 'version': 'v1', 'book_ref': 'owned@v1',
            'source_sha256': 'a' * 64, 'pdf_pages': [1, 2], 'candidate_pdf_pages': [1, 2]}
        line = engine._source_line(evidence, 'http://127.0.0.1/localmm/api/temporary-contexts/' + 'e' * 32)
        self.assertIn('本次文档', line)
        self.assertIn('待核验', line)
        self.assertIn('source.original', line)

    def test_scope_prompt_is_conditional_and_does_not_certify_uploaded_claims(self):
        engine = RagEngine.__new__(RagEngine)
        self.assertEqual(engine._answer_prompt(), ANSWER_SYSTEM)
        engine.book_profiles = {'owned@v1': self.profile}
        prompt = engine._answer_prompt()
        self.assertIn('source_scope', prompt)
        self.assertIn('不是已经核实的教材结论', prompt)

    def test_rescued_evidence_and_visual_labels_keep_temporary_candidate_scope(self):
        engine = RagEngine.__new__(RagEngine)
        engine.book_profiles = {'owned@v1': self.profile}
        evidence = engine._profile_evidence(self.profile)
        self.assertEqual(evidence.get('source_scope'), 'temporary_document')
        self.assertEqual(evidence.get('temporary_document_id'), 'c' * 32)
        rendered = engine._attached_page_markdown([
            {**evidence, 'pdf_page': 1, 'sha256': 'd'*64}],
            [{**evidence, 'id': 'E1', 'pdf_pages': [1, 3], 'candidate_pdf_pages': [1, 3],
              'attached_pdf_pages': [1]}], 'http://127.0.0.1/context')
        self.assertIn('本次文档', rendered)
        self.assertIn('生成 PDF 候选页', rendered)
        self.assertIn('候选页3', rendered)
        self.assertNotIn('候选页2', rendered)
        self.assertNotIn('教材原图', rendered)

    def test_question_only_public_route_cannot_silently_discard_attached_material(self):
        self.assertFalse(public_eligible('解释我上传的讲义', enabled=True, online=True, requires_document_context=True))
        self.assertTrue(public_eligible('什么是露点？', enabled=True, online=True))

if __name__ == '__main__': unittest.main()
