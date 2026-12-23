"""Approved startup configuration must preserve local and scoped-book routing."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from localmm_rag.engine import RagEngine
from localmm_rag.public_chat import configure_public_lookup,public_eligible

class PublicConfigurationTests(unittest.TestCase):
    def test_optional_preview_does_no_source_work_without_a_control_or_online_review(self):
        engine=self.engine();engine.library_only=False
        engine.index.chunks={'c':{'chunk_id':'c','semantic_text':'原文','pdf_page_start':1,'pdf_page_end':1,'image_paths':[]}}
        engine.retrieve=Mock(return_value={'selected_ids':['c'],'plan':{},'reference_edges':[]})
        engine.generator=SimpleNamespace(model='fixture9b',generate=Mock(return_value={'content':json.dumps({
          'status':'partial','claims':[{'text':'部分解释','evidence_ids':['E1']}]})}))
        with patch('localmm_rag.engine.local_draft_preview',return_value=None) as preview:
            engine._chat('什么是相对湿度？',{'trace_id':'no_progress','allow_codex':False})
        preview.assert_not_called()

    def engine(self):
        engine=RagEngine.__new__(RagEngine);engine.public_lookup_enabled=False
        engine.runtime_identity={};engine.library_only=True;engine.book_profiles={};engine.annotations={}
        engine.index=SimpleNamespace(chunks={})
        answer={'status':'partial','claims':[{'text':'公开解释','source_ids':['W1']}],
          'sources':[{'id':'W1','title':'Actual source','url':'https://www.weather.gov/a','page_open_observed':False}], 'images':[]}
        engine.fallback=SimpleNamespace(public_reference_binding=False,generate_public=Mock(return_value={
          'public_answer':answer,'model':'selected-model','reasoning_effort':'medium'}))
        return engine

    def test_approved_startup_enables_both_flags_and_records_scope(self):
        engine=self.engine();configure_public_lookup(engine,enabled=True)
        self.assertTrue(engine.public_lookup_enabled);self.assertTrue(engine.fallback.public_reference_binding)
        self.assertEqual(engine.runtime_identity['public_lookup']['source_binding'],'provider_ref_v1')
        self.assertEqual(engine.runtime_identity['public_lookup']['input_policy'],'only_current_and_resolved_questions')
        configure_public_lookup(engine,enabled=False)
        self.assertFalse(engine.public_lookup_enabled);self.assertFalse(engine.fallback.public_reference_binding)

    def test_invalid_boolean_does_not_half_enable_the_engine(self):
        for bad in ('true',1,None):
            engine=self.engine()
            with self.subTest(bad=bad),self.assertRaises(ValueError):configure_public_lookup(engine,enabled=bad)
            self.assertFalse(engine.public_lookup_enabled);self.assertFalse(engine.fallback.public_reference_binding)
            self.assertEqual(engine.runtime_identity,{})

    def test_missing_reference_capability_refuses_before_mutation(self):
        engine=self.engine();del engine.fallback.public_reference_binding
        with self.assertRaises(ValueError):configure_public_lookup(engine,enabled=True)
        self.assertFalse(engine.public_lookup_enabled);self.assertEqual(engine.runtime_identity,{})

    def test_book_binding_inherits_policy_and_shared_reference_fallback(self):
        engine=self.engine();configure_public_lookup(engine,enabled=True)
        index=SimpleNamespace(chunks={},members=[],manifest={'books':[]})
        scoped=RagEngine.for_books(engine,[],index)
        self.assertTrue(scoped.public_lookup_enabled);self.assertIs(scoped.fallback,engine.fallback)
        self.assertTrue(scoped.fallback.public_reference_binding)
        self.assertEqual(scoped.runtime_identity['public_lookup'],engine.runtime_identity['public_lookup'])

    def test_supported_concept_still_uses_one_local_answer(self):
        engine=self.engine();configure_public_lookup(engine,enabled=True);engine.library_only=False
        engine.index.chunks={'c':{'chunk_id':'c','semantic_text':'相对湿度是接近饱和的程度。','pdf_page_start':1,'pdf_page_end':1,'image_paths':[]}}
        engine.retrieve=Mock(return_value={'selected_ids':['c'],'plan':{},'reference_edges':[]})
        engine.generator=SimpleNamespace(model='fixture9b',generate=Mock(return_value={'content':json.dumps({
          'status':'answered','claims':[{'text':'相对湿度表示接近饱和的程度。','evidence_ids':['E1']}]})}))
        reply=engine._chat('什么是相对湿度？',{'trace_id':'local','allow_codex':True})
        self.assertEqual(reply['answered_by']['backend'],'local')
        self.assertEqual(engine.generator.generate.call_count,1);engine.fallback.generate_public.assert_not_called()

    def test_online_image_inference_and_strict_scope_guards_remain(self):
        engine=self.engine();configure_public_lookup(engine,enabled=True)
        for question,extra in [('概念是什么',{'online':False}),('这张图是什么',{'visual':True}),
          ('能否判断',{'reasoning':True}),('仅根据这本教材回答',{})]:
            options={'enabled':engine.public_lookup_enabled,'online':True,'has_evidence':False,**extra}
            with self.subTest(question=question):self.assertFalse(public_eligible(question,**options))

    def test_unsupported_concept_keeps_private_evidence_out_of_public_call(self):
        engine=self.engine();configure_public_lookup(engine,enabled=True);engine.library_only=False
        engine.index.chunks={'c':{'chunk_id':'c','semantic_text':'PRIVATE_UNRELATED_SOURCE','pdf_page_start':1,'pdf_page_end':1,'image_paths':[]}}
        engine.retrieve=Mock(return_value={'selected_ids':['c'],'plan':{},'reference_edges':[]})
        engine.generator=SimpleNamespace(model='fixture9b',generate=Mock(return_value={'content':json.dumps({
          'status':'insufficient','claims':[{'text':'现有摘录不足以解释缓存。','evidence_ids':[]}]})}))
        record={'trace_id':'public','allow_codex':True};reply=engine._chat('浏览器缓存是什么？',record)
        self.assertEqual(reply['answer_origin'],'public_web')
        self.assertEqual(engine.fallback.generate_public.call_count,1)
        self.assertNotIn('PRIVATE_UNRELATED_SOURCE',str(engine.fallback.generate_public.call_args))
        self.assertIn('PRIVATE_UNRELATED_SOURCE',record['evidence'][0]['text'])
