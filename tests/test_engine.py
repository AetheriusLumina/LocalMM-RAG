"""Diversification retains the original retrieval when a rewrite regresses."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.engine import select_evidence_ids, requires_visual, RagEngine, needs_codex
from unittest.mock import patch
from urllib.error import URLError
from types import SimpleNamespace
import json


def checked_codex_answer(answer='有四类。[E1]',status='answered',coverage='complete',draft='not_provided'):
    return {'content':json.dumps({'status':status,'answer':answer,'upstream_review':{'coverage':coverage,
        'evidence_checks':[{'evidence_id':'E1','usefulness':'direct' if coverage=='complete' else 'context','reason':'当前问题的证据检查'}],
        'draft_check':{'decision':draft,'useful_parts':['草稿的不足说明'] if draft=='useful' else [],'issues':[]}}})}


class EngineTests(unittest.TestCase):
    def test_selected_file_controls_source_title(self):
        engine=RagEngine.__new__(RagEngine)
        evidence={'id':'E1','pdf_pages':[4,5]}
        for name in ['甲档案','乙资料','修订版']:
            engine.pdf=Path(name+'.pdf')
            line=engine._source_line(evidence,'http://localhost')
            self.assertIn('《'+name+'》',line)
            self.assertIn('#page=4',line)
        with self.assertRaisesRegex(ValueError,'book_root'):
            RagEngine('unused')

    def test_unknown_terms_use_task_and_visual_context(self):
        for name in ['甲标记','乙线','新对象']:
            self.assertTrue(requires_visual('原图里的'+name+'在哪一侧？'))
            self.assertTrue(requires_visual('这条'+name+'朝哪边？'))
            self.assertFalse(requires_visual(name+'的定义是什么？'))
            self.assertFalse(requires_visual('改变条件后，'+name+'会朝哪边偏，为什么？'))
        self.assertTrue(requires_visual('请核对绿色标记的位置'))
        self.assertTrue(requires_visual('轮廓线怎么辨认？'))

    def test_insufficient_local_draft_and_evidence_are_sent_for_codex_review(self):
        engine=RagEngine.__new__(RagEngine)
        engine.index=SimpleNamespace(chunks={'c':{'chunk_id':'c','pdf_page_start':1,'pdf_page_end':1,
            'semantic_text':'教材方法说明','image_paths':[]}});engine.annotations={}
        draft={'status':'insufficient','answer':'当前证据不足以提供所求数据。'}
        engine.generator=SimpleNamespace(generate=lambda *args,**kwargs:{'content':json.dumps({
            'status':'insufficient','claims':[{'text':draft['answer'],'evidence_ids':[]}]})})
        calls=[]
        def codex(system,user,schema,assets,**kwargs):
            calls.append((system,json.loads(user),schema))
            return checked_codex_answer('当前证据不足。','insufficient','none','useful')
        engine.fallback=SimpleNamespace(generate=codex)
        with patch.object(engine,'retrieve',return_value={'selected_ids':['c'],'plan':{}}),patch.object(engine,'_page_assets',return_value=[]):
            record={'trace_id':'test'};result=engine._chat('提供某次实际观测数据',record)
        self.assertEqual(calls[0][1]['local_draft']['validated_answer']['status'],'insufficient')
        self.assertEqual(len(calls[0][1]['evidence']),1)
        self.assertIn('upstream_review',calls[0][2]['required'])
        self.assertEqual(record['upstream_review']['draft_check']['decision'],'useful')
        self.assertEqual(result['status'],'insufficient')

    def test_original_and_planned_evidence_have_independent_slots(self):
        original=['a','b','gold','d','e','f']
        planned=['x','y','z','t','u','v']
        selected=select_evidence_ids(original,planned)
        self.assertIn('gold',selected)
        self.assertIn('u',selected)
        self.assertEqual(len(selected),10)

    def test_same_source_is_not_duplicated(self):
        self.assertEqual(select_evidence_ids(['a','b'],['a','c']),['a','b','c'])

    def test_meteorological_visual_terms_require_pixels(self):
        for q in ['风羽朝哪边？','冷锋如何画？','锋面线如何表示？','槽线方向？','切变线怎么辨认？']:
            self.assertTrue(requires_visual(q),q)

    def test_failed_chat_persists_a_failure_trace(self):
        engine=RagEngine.__new__(RagEngine)
        engine.runtime_identity={'source_sha256':'test'}
        engine.trace_dir=Path('unused')
        with patch.object(engine,'_chat',side_effect=URLError('offline')),patch('localmm_rag.engine.write_json') as saved:
            with self.assertRaises(URLError):engine.chat('问题')
        self.assertEqual(saved.call_args[0][1]['status'],'failed')
        self.assertIn('offline',saved.call_args[0][1]['error'])

    def test_interrupted_chat_does_not_leave_a_running_status_in_saved_trace(self):
        engine=RagEngine.__new__(RagEngine);engine.runtime_identity={};engine.trace_dir=Path('unused')
        with patch.object(engine,'_chat',side_effect=KeyboardInterrupt()),patch('localmm_rag.engine.write_json') as saved:
            with self.assertRaises(KeyboardInterrupt):engine.chat('问题')
        self.assertEqual(saved.call_args[0][1]['status'],'interrupted')

    def test_visual_uncertain_or_failed_local_answers_route_to_codex(self):
        self.assertTrue(needs_codex(True,'answered'))
        self.assertTrue(needs_codex(False,'insufficient'))
        self.assertTrue(needs_codex(False,'partial'))
        self.assertTrue(needs_codex(False,'answered',validation_failed=True))
        self.assertFalse(needs_codex(False,'answered'))

    def test_text_only_citation_is_not_reported_as_an_attached_original_page(self):
        # An image of page 81 does not verify the text evidence from pages 79–80.
        engine=RagEngine.__new__(RagEngine)
        engine.index=SimpleNamespace(chunks={'c':{'chunk_id':'c','pdf_page_start':79,'pdf_page_end':81,
            'semantic_text':'锋面有四类。','image_paths':[]}})
        engine.annotations={}
        engine.fallback=SimpleNamespace(generate=lambda *args,**kwargs:checked_codex_answer())
        retrieval={'selected_ids':['c'],'plan':{}}
        image={'pdf_page':81,'sha256':'a'*64,'path':'private.png','evidence_ids':[]}
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[image]):
            reply=engine._chat('锋面符号怎么画？',{'trace_id':'test'})
        self.assertEqual(reply['sources'][0].get('attached_pdf_pages'),[])
        self.assertIn('未附原页图片',reply['answer'])
        self.assertIn('79–81',reply['answer'])
        image['evidence_ids']=['E1']
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[image]):
            partial=engine._chat('锋面符号怎么画？',{'trace_id':'test'})
        self.assertEqual(partial['sources'][0]['attached_pdf_pages'],[81])
        self.assertIn('PDF页79、80 未附原页图片',partial['answer'])
