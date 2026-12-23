"""Explicit inference-audit intent cannot be waived by a local answered label."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from localmm_rag.engine import RagEngine
from localmm_rag.reasoning_routing import inference_audit


class ReasoningRoutingTests(unittest.TestCase):
    def test_explicit_inference_audits_are_distinct_from_concept_questions(self):
        for query in [
            '仅凭风向由低到高顺时针偏转，就能判断有上升运动吗？',
            '能否据此推断冷锋已经过境？',
            '湿度升高是否必然说明马上降水？',
            '温差越大，锋面坡度就一定越小吗？',
            '请核查这个推理是否成立，并说明哪些结论还不能推出。',
            '结合锋面垂直结构、低层水汽和高空槽，判断降水何时增强，哪些还缺资料？',
            'Can we infer ascent solely from clockwise wind turning?',
            '请综合多个条件诊断是否有上升运动，并指出哪些条件尚不充分。',
            '综合多项观测判断是否存在明显暖平流。',
        ]:
            with self.subTest(query=query):self.assertIsNotNone(inference_audit(query))
        for query in [
            '什么是冷锋？','地转风成立的条件是什么？','风廓线是什么，有哪些用途？',
            '锋面为什么会倾斜？','S波段和X波段雷达有什么区别？',
            '什么是混合比？','请解释地转风的原理。','What is a cold front?',
            '综合诊断的适用条件和判断标准是什么？',
            '请解释综合诊断的适用条件和判断标准。',
            '综合指数是什么，可以判断什么？',
        ]:
            with self.subTest(query=query):self.assertIsNone(inference_audit(query))

    def make_engine(self, local_status='answered'):
        engine=RagEngine.__new__(RagEngine)
        engine.index=SimpleNamespace(chunks={'c':{'chunk_id':'c','pdf_page_start':1,'pdf_page_end':1,
            'semantic_text':'单个风场特征只能提供线索，须结合其他观测。','image_paths':[]}})
        engine.annotations={};calls={'local':0,'codex':[]}
        def local(*args,**kwargs):
            calls['local']+=1
            return {'content':json.dumps({'status':local_status,'claims':[
                {'text':'已有特征可以提供线索。','evidence_ids':['E1']}]})}
        def codex(system,user,schema,assets,**kwargs):
            calls['codex'].append({'system':system,'input':json.loads(user)})
            return {'content':json.dumps({'status':'partial','answer':'现有材料只能提供线索，尚不足以推出结论。[E1]',
                'upstream_review':{'coverage':'partial','evidence_checks':[{'evidence_id':'E1',
                    'usefulness':'direct','reason':'说明单一量的推断边界'}],
                    'draft_check':{'decision':'not_provided','useful_parts':[],'issues':[]}}})}
        engine.generator=SimpleNamespace(generate=local,model='local-test')
        engine.fallback=SimpleNamespace(generate=codex)
        return engine,calls

    def chat(self,engine,query,record):
        with patch.object(engine,'retrieve',return_value={'selected_ids':['c'],'plan':{}}),\
             patch.object(engine,'_page_assets',return_value=[]):
            return engine._chat(query,record)

    def test_requested_inference_audit_skips_local_answer_and_preserves_source_for_codex(self):
        engine,calls=self.make_engine();query='仅凭湿度升高就能推断将要降水吗？'
        record={'trace_id':'test','allow_codex':True}
        result=self.chat(engine,query,record)
        self.assertEqual(calls['local'],0)
        self.assertEqual(len(calls['codex']),1)
        payload=calls['codex'][0]['input']
        self.assertEqual(payload['original_question'],query)
        self.assertEqual(payload['evidence'][0]['text'],'单个风场特征只能提供线索，须结合其他观测。')
        self.assertIsNone(payload['local_draft'])
        self.assertEqual(record['fallback_reason'],'requested_inference_audit')
        self.assertEqual(result['answered_by']['backend'],'codex')

    def test_offline_inference_keeps_useful_text_but_cannot_present_unreviewed_answered(self):
        engine,calls=self.make_engine();record={'trace_id':'test','allow_codex':False}
        result=self.chat(engine,'仅凭湿度升高就能推断将要降水吗？',record)
        self.assertEqual(calls['local'],1);self.assertEqual(calls['codex'],[])
        self.assertEqual(result['status'],'partial')
        self.assertIn('已有特征可以提供线索',result['answer'])
        self.assertEqual(record['local_inference_gate']['model_status'],'answered')
        self.assertEqual(result['sources'][0]['id'],'E1')
        self.assertFalse(result['requires_network'])

    def test_simple_concept_stays_local(self):
        engine,calls=self.make_engine();record={'trace_id':'test','allow_codex':True}
        result=self.chat(engine,'什么是冷锋？',record)
        self.assertEqual(calls['local'],1);self.assertEqual(calls['codex'],[])
        self.assertEqual(result['status'],'answered')
        self.assertEqual(result['answered_by']['backend'],'local')

    def test_intent_rewrite_cannot_erase_the_current_users_inference_audit(self):
        engine,calls=self.make_engine()
        record={'trace_id':'test','allow_codex':True,'conversation_input':{'messages':[]}}
        with patch('localmm_rag.engine.resolve_question',return_value='湿度升高的含义'):
            result=self.chat(engine,'能否据此推断将要降水？',record)
        self.assertEqual(calls['local'],0)
        self.assertEqual(result['answered_by']['backend'],'codex')
        self.assertEqual(calls['codex'][0]['input']['original_question'],'能否据此推断将要降水？')

    def test_offline_gate_never_upgrades_insufficient_or_clarify(self):
        for status in ['insufficient','clarify']:
            with self.subTest(status=status):
                engine,calls=self.make_engine(status)
                result=self.chat(engine,'能否据此推断将要降水？',{'trace_id':'test','allow_codex':False})
                self.assertEqual(result['status'],status)
                self.assertEqual(calls['codex'],[])

    def test_inference_review_uses_existing_pages_and_all_navigation_without_selection_turn(self):
        engine,calls=self.make_engine();engine.rescue_navigation=True
        context={'candidates':[{'id':'P01','book_id':'book_a','pdf_page':2,'chapter':['推理边界'],
            'captions':[],'preview':'定位摘要','routes':['dense']}],'primary_ids':['P01'],
            'chapter_outline':[{'book_id':'book_a','heading_path':['推理边界'],'pdf_page_range':[1,3]}]}
        with patch.object(engine,'_navigation_context',return_value=context),\
             patch.object(engine,'_prepare_rescue',side_effect=AssertionError('unnecessary selection turn')),\
             patch.object(engine,'_existing_rescue_assets',return_value=[]):
            result=self.chat(engine,'能否据此推断将要降水？',{'trace_id':'test','allow_codex':True})
        self.assertEqual(len(calls['codex']),1)
        self.assertEqual(calls['codex'][0]['input']['navigation']['chapter_outline'],[[0,[0],1,3]])
        self.assertEqual(calls['codex'][0]['input']['navigation']['candidates'][0]['id'],'P01')
        self.assertEqual(result['status'],'partial')

    def test_failed_navigation_still_supplies_original_evidence_for_inference_review(self):
        engine,calls=self.make_engine();engine.rescue_navigation=True
        record={'trace_id':'test','allow_codex':True}
        with patch.object(engine,'_navigation_context',side_effect=ValueError('damaged navigation')),\
             patch.object(engine,'_existing_rescue_assets',return_value=[]):
            result=self.chat(engine,'能否据此推断将要降水？',record)
        self.assertEqual(len(calls['codex']),1)
        self.assertEqual(calls['codex'][0]['input']['evidence'][0]['id'],'E1')
        self.assertIn('damaged navigation',record['rescue']['navigation_error'])
        self.assertEqual(result['status'],'partial')

    def test_multi_condition_task_and_topic_explanation_use_different_answerers(self):
        for query,backend in [
            ('请综合多个条件诊断是否有上升运动，并指出哪些条件尚不充分。','codex'),
            ('综合诊断的适用条件和判断标准是什么？','local'),
            ('请解释综合诊断的适用条件和判断标准。','local'),
        ]:
            with self.subTest(query=query):
                engine,calls=self.make_engine()
                result=self.chat(engine,query,{'trace_id':'test','allow_codex':True})
                self.assertEqual(result['answered_by']['backend'],backend)
                self.assertEqual(calls['local'],1 if backend=='local' else 0)
