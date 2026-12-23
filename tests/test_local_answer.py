"""Claims keep local citations explicit without accepting ungrounded syntax."""
import importlib.util
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))


class LocalAnswerTests(unittest.TestCase):
    def test_only_extra_referenced_image_tables_are_deferred_for_concepts(self):
        adapter=self.module()
        self.assertTrue(hasattr(adapter,'local_evidence_context'))
        rows=[{'id':'E1','chunk_id':'body','content_type':'text','image_paths':[]},
              {'id':'E2','chunk_id':'direct-table','content_type':'table','image_paths':['direct.png']},
              {'id':'E3','chunk_id':'extra-table','content_type':'table','image_paths':['extra.png']},
              {'id':'E4','chunk_id':'extra-figure','content_type':'image','image_paths':['figure.png']}]
        edges=[{'to':'extra-table'},{'to':'extra-figure'}]
        context,deferred=adapter.local_evidence_context('锋面有哪些类型？',rows,edges,False)
        self.assertEqual([e['id'] for e in context],['E1','E2','E4'])
        self.assertEqual(deferred,['E3'])
        self.assertEqual(len(rows),4)  # Full originals remain available to Codex.
        self.assertEqual(adapter.local_evidence_context('图中符号是什么？',rows,edges,True),(rows,[]))
        self.assertEqual(adapter.local_evidence_context('恢复气压值需要参考什么？',rows,edges,False),(rows,[]))

    def test_local_sources_offer_pages_without_claiming_pixels_were_read(self):
        from localmm_rag.engine import RagEngine
        from types import SimpleNamespace
        from unittest.mock import patch
        import json
        engine=RagEngine.__new__(RagEngine);engine.annotations={};engine.asset_base_url='http://127.0.0.1:8769'
        engine.index=SimpleNamespace(chunks={'c':{'chunk_id':'c','pdf_page_start':79,'pdf_page_end':80,
            'semantic_text':'教材定义','image_paths':[]}})
        engine.generator=SimpleNamespace(model='qwen3.5:9b',generate=lambda *a,**k:{'content':json.dumps({
            'status':'answered','claims':[{'text':'教材定义。','evidence_ids':['E1']}]})})
        with patch.object(engine,'retrieve',return_value={'selected_ids':['c'],'plan':{}}):
            reply=engine._chat('什么是锋面？',{'trace_id':'test'})
        self.assertIn('http://127.0.0.1:8769/sources/textbook.pdf#page=79',reply['answer'])
        self.assertIn('不代表本轮模型已读原页',reply['answer'])
        self.assertEqual(reply['visual_status'],'not_read')

    def module(self):
        self.assertIsNotNone(importlib.util.find_spec('localmm_rag.local_answer'))
        from localmm_rag import local_answer
        return local_answer

    def test_each_claim_gets_only_its_model_declared_citations(self):
        adapter=self.module()
        result=adapter.canonical_answer({'status':'answered','claims':[
            {'text':'中心气压低于四周。','evidence_ids':['E1']},
            {'text':'按结构分为两类。','evidence_ids':['E2','E2']}]},['E1','E2'])
        self.assertEqual(result['answer'],'中心气压低于四周。 [E1]\n\n按结构分为两类。 [E2]')
        self.assertEqual(result['evidence_ids'],['E1','E2'])

    def test_one_cited_claim_does_not_hide_an_uncited_claim(self):
        adapter=self.module()
        with self.assertRaises(ValueError):adapter.canonical_answer({'status':'answered','claims':[
            {'text':'有来源。','evidence_ids':['E1']},{'text':'缺来源。','evidence_ids':[]}]},['E1'])

    def test_unknown_ids_or_inconsistent_inline_citations_are_rejected(self):
        adapter=self.module()
        for text,ids in [('事实。',['E2']),('事实。[E2]',['E1']),('![x](http://invalid)', ['E1'])]:
            with self.assertRaises(ValueError):adapter.canonical_answer({'status':'answered','claims':[
                {'text':text,'evidence_ids':ids}]},['E1'])

    def test_no_evidence_status_can_report_absence_without_fake_citations(self):
        result=self.module().canonical_answer({'status':'insufficient','claims':[
            {'text':'教材没有所求的当日观测。','evidence_ids':[]}]},['E1'])
        self.assertEqual(result['status'],'insufficient')
        self.assertEqual(result['evidence_ids'],[])

    def test_schema_choices_come_from_this_evidence_bundle(self):
        schema=self.module().local_answer_schema(['E3','E7'])
        self.assertEqual(schema['properties']['claims']['items']['properties']['evidence_ids']['items']['enum'],['E3','E7'])


class FormulaEscapes(unittest.TestCase):
    def test_recover_only_the_command_in_an_inline_formula(self):
        from localmm_rag.local_answer import normalize_claim_math,canonical_answer
        original={'text':'示例 $\frac{\text{a}}{b}$','evidence_ids':['E4']}
        value,count=normalize_claim_math({'status':'answered','claims':[original]})
        self.assertEqual(count,2)
        self.assertIn('\x0c',original['text'])
        self.assertEqual(canonical_answer(value,['E4'])['answer'],r'示例 $\frac{\text{a}}{b}$ [E4]')
        with self.assertRaises(ValueError):canonical_answer(value,['E5'])
        again,n=normalize_claim_math(value)
        self.assertEqual((again,n),(value,0))

    def test_other_control_characters_remain_invalid(self):
        from localmm_rag.local_answer import normalize_claim_math,canonical_answer
        for text in ['\frac{p}{q}', '$\frac{p}{q}', '$\frac{p}{q$','$a\tab$','$a\betaone$']:
            value,n=normalize_claim_math({'status':'answered','claims':[dict(text=text,evidence_ids=['E1'])]})
            self.assertEqual(n,0)
            with self.assertRaises(ValueError):canonical_answer(value,['E1'])


if __name__=='__main__':unittest.main()
