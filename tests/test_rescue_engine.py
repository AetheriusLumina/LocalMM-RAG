"""Exercise actual fallback orchestration with only model/render boundaries fake."""
import json
from pathlib import Path
import tempfile
import sys
import time
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import jieba

cache=Path.cwd()/'workspace/cache/retrieval/jieba';cache.mkdir(parents=True,exist_ok=True)
jieba.dt.tmp_dir=str(cache)

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.engine import RagEngine


def fixture():
    engine=RagEngine.__new__(RagEngine);engine.rescue_navigation=True;engine.annotations={}
    rows=[{'chunk_id':f'c{n}','book_id':'book','pdf_page_start':n,'pdf_page_end':n,
        'semantic_text':text,'text':text,'image_paths':[],
        'source_blocks':[{'block_id':f'b{n}','pdf_page':n}]} for n,text in [(1,'已有完整说明。'),(2,'目标符号为实线。')]]
    engine.index=SimpleNamespace(chunks={c['chunk_id']:c for c in rows})
    retrieval={'selected_ids':['c1'],'plan':{},'routes':{'dense':[{'chunk_id':'c1','score':.9},{'chunk_id':'c2','score':.8}]}}
    return engine,retrieval


def answer(ids=('E1',),draft='not_provided'):
    return {'content':json.dumps({'status':'answered','answer':'目标使用实线。['+ids[-1]+']',
        'upstream_review':{'coverage':'complete','evidence_checks':[
            {'evidence_id':cid,'usefulness':'direct','reason':'来源支持当前问题'} for cid in ids],
            'draft_check':{'decision':draft,'useful_parts':[],'issues':[]}}})}


class RescueEngineTests(unittest.TestCase):
    def test_chat_delivers_selection_quota_as_unverified_online_failure(self):
        engine,retrieval=fixture();engine.runtime_identity={};engine.time_budget=160
        error=RuntimeError('provider refused');error.codex_trace={'failure_kind':'usage_limit','requires_network':True}
        calls=[]
        def model(*args,**kwargs):calls.append(True);raise error
        engine.fallback=SimpleNamespace(generate=model)
        with tempfile.TemporaryDirectory() as directory:
            engine.trace_dir=Path(directory)
            with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
                response=engine.chat('目标符号如何表示？')
            self.assertEqual(len(calls),1)
            self.assertEqual(response['failure_kind'],'usage_limit')
            self.assertTrue(response['requires_network'])
            self.assertEqual(response['status'],'insufficient')
            self.assertEqual(len(list(engine.trace_dir.glob('*.json'))),1)

    def test_explicit_selection_usage_limit_does_not_start_a_second_online_call(self):
        engine,retrieval=fixture();record={'trace_id':'test','deadline':time.monotonic()+160}
        error=RuntimeError('provider rejected request');error.codex_trace={'failure_kind':'usage_limit'}
        calls=[]
        def model(*args,**kwargs):calls.append(True);raise error
        engine.fallback=SimpleNamespace(generate=model)
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            with self.assertRaises(RuntimeError):engine._chat('目标符号如何表示？',record)
        self.assertEqual(len(calls),1)
        self.assertEqual(record['rescue']['selection_failure_trace']['failure_kind'],'usage_limit')

    def test_degraded_usage_limit_is_explicit_and_keeps_navigation_without_raw_provider_text(self):
        engine,_=fixture()
        record={'trace_id':'quota','evidence':[{'id':'E1','pdf_pages':[1,1]}],
                'codex_failure':{'failure_kind':'usage_limit','requires_network':True,'private':'private-account-detail'}}
        response=engine._degraded_delivery(record)
        self.assertEqual(response.get('failure_kind'),'usage_limit')
        self.assertIn('额度',response['answer']);self.assertIn('PDF页1',response['answer'])
        self.assertNotIn('private-account-detail',response['answer'])
        self.assertEqual(response['visual_status'],'not_verified')
        self.assertTrue(response['requires_network'])

    def test_image_links_use_the_actual_server_origin(self):
        engine,retrieval=fixture();engine.asset_base_url='http://127.0.0.1:8768'
        engine.fallback=SimpleNamespace(generate=lambda *args,**kwargs:answer())
        image={'pdf_page':1,'sha256':'b'*64,'path':'private.png','evidence_ids':['E1']}
        # With no deadline this fixture takes the existing-page fallback path.
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[image]):
            response=engine._chat('目标符号如何表示？',{'trace_id':'test','deadline':None})
        self.assertIn('http://127.0.0.1:8768/assets/'+'b'*64,response['answer'])
        self.assertNotIn('http://127.0.0.1:8767/assets/',response['answer'])

    def test_selected_page_adds_source_and_image_while_original_evidence_is_retained(self):
        engine,retrieval=fixture();record={'trace_id':'test','deadline':time.monotonic()+160}
        received=[]
        def model(system,user,schema,assets,**kwargs):
            value=json.loads(user);received.append(value)
            if 'clue_ids' in schema['properties']:
                return {'content':json.dumps({'clue_ids':['P02'],'reason':'读取目标符号','missing_information':[],'needs_clarification':False})}
            return answer(('E1','E2'))
        engine.fallback=SimpleNamespace(generate=model)
        image={'pdf_page':2,'sha256':'a'*64,'path':'private.png','evidence_ids':['E2']}
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_render_pages',return_value=[image]):
            response=engine._chat('目标符号如何表示？',record)
        self.assertEqual(response['sources'][0]['pdf_pages'],[2,2])
        self.assertEqual(response['sources'][0]['attached_pdf_pages'],[2])
        self.assertEqual(received[-1]['evidence'][0]['text'],'已有完整说明。')
        self.assertEqual(record['rescue']['selected_pages'],[('book',2)])
        self.assertIn('目标符号为实线。',received[-1]['evidence'][1]['text'])

    def test_invalid_selection_is_retained_and_falls_back_to_existing_evidence(self):
        engine,retrieval=fixture();record={'trace_id':'test','deadline':time.monotonic()+160}
        bad=json.dumps({'clue_ids':['P99'],'reason':'错误请求','missing_information':[],'needs_clarification':False})
        def model(system,user,schema,assets,**kwargs):
            return {'content':bad} if 'clue_ids' in schema['properties'] else answer()
        engine.fallback=SimpleNamespace(generate=model)
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            response=engine._chat('目标符号如何表示？',record)
        self.assertEqual(response['sources'][0]['chunk_id'],'c1')
        self.assertEqual(record['rescue']['selection_trace']['content'],bad)
        self.assertIn('ValueError',record['rescue']['error'])

    def test_low_remaining_budget_keeps_clues_and_uses_single_final_call(self):
        engine,retrieval=fixture();record={'trace_id':'test','deadline':time.monotonic()+70}
        engine.fallback=SimpleNamespace(generate=lambda *args,**kwargs:answer())
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            response=engine._chat('目标符号如何表示？',record)
        self.assertEqual(response['status'],'answered')
        self.assertEqual(record['rescue']['mode'],'single_phase_time_budget')
        self.assertEqual(len(record['rescue']['context']['candidates']),2)

    def test_subprocess_timeout_keeps_failure_trace_and_finishes_existing_fallback(self):
        engine,retrieval=fixture();record={'trace_id':'test','deadline':time.monotonic()+160}
        error=subprocess.TimeoutExpired(['codex'],40);error.codex_trace={'timed_out':True,'partial':'retained'}
        def model(system,user,schema,assets,**kwargs):
            if 'clue_ids' in schema['properties']:raise error
            return answer()
        engine.fallback=SimpleNamespace(generate=model)
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            response=engine._chat('目标符号如何表示？',record)
        self.assertEqual(response['status'],'answered')
        self.assertEqual(record['rescue']['mode'],'single_phase_selection_failure')
        self.assertEqual(record['rescue']['selection_failure_trace']['partial'],'retained')

    def test_empty_page_selection_preserves_existing_visual_attachments(self):
        engine,retrieval=fixture();record={'trace_id':'test','deadline':time.monotonic()+160}
        def model(system,user,schema,assets,**kwargs):
            return {'content':json.dumps({'clue_ids':[],'reason':'已有证据足够','missing_information':[],'needs_clarification':False})} if 'clue_ids' in schema['properties'] else answer()
        engine.fallback=SimpleNamespace(generate=model)
        image={'pdf_page':1,'sha256':'b'*64,'path':'private.png','evidence_ids':['E1']}
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[image]):
            response=engine._chat('目标符号如何表示？',record)
        self.assertEqual(response['visual_status'],'codex_images_attached')
        self.assertEqual(response['sources'][0]['attached_pdf_pages'],[1])

    def test_page_rendering_cannot_consume_the_final_answer_reserve(self):
        engine,retrieval=fixture();record={'trace_id':'test','deadline':time.monotonic()+160}
        def model(system,user,schema,assets,**kwargs):
            return {'content':json.dumps({'clue_ids':['P02'],'reason':'补读','missing_information':[],'needs_clarification':False})} if 'clue_ids' in schema['properties'] else answer(('E1','E2'))
        def render(pages,bundle,deadline):
            self.assertLessEqual(deadline,record['deadline']-45)
            return []
        engine.fallback=SimpleNamespace(generate=model)
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_render_pages',side_effect=render):
            response=engine._chat('目标符号如何表示？',record)
        self.assertEqual(response['status'],'answered')
