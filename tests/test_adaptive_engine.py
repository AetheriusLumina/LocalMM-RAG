"""Exercise actual engine routing with only model/render boundaries replaced."""
import json
import hashlib
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from test_rescue_engine import fixture,answer
from test_attachment_engine import asset
from localmm_rag.engine import RagEngine
from localmm_rag.adaptive_reader import bind_page_evidence

def final(ids=('E1',)):
    return {'content':json.dumps({'decision':{'action':'answer','result':json.loads(answer(ids)['content'])}})}

class AdaptiveEngineTests(unittest.TestCase):
    def test_invalid_catalog_binding_keeps_original_navigation_only_in_private_audit(self):
        engine,retrieval=self.engine();record={'trace_id':'invalid-binding','deadline':time.monotonic()+160};seen=[]
        context=engine._navigation_context('目标',retrieval)
        import copy
        original=copy.deepcopy(context)
        # One invalid candidate must not erase the valid original clues/audit.
        original['candidates'].append({'id':'P99','book_id':'book','pdf_page':99})
        def model(system,user,schema,assets,**kwargs):seen.append(json.loads(user));return final()
        engine.fallback=SimpleNamespace(generate=model)
        with patch.object(engine,'retrieve',return_value=retrieval),\
             patch.object(engine,'_navigation_context',return_value=original),\
             patch.object(engine,'_page_assets',return_value=[]):
            result=engine._chat('目标符号如何表示？',record)
        self.assertEqual(result['status'],'answered')
        self.assertEqual(record['bounded_reader']['full_navigation_context'],original)
        self.assertTrue(record['bounded_reader']['navigation_error'])
        self.assertEqual(seen[0]['navigation']['clues'],[])
        self.assertNotIn('P99',json.dumps(seen[0],ensure_ascii=False))

    def test_broken_optional_navigation_still_reviews_original_complete_evidence(self):
        engine,retrieval=self.engine();seen=[];record={'trace_id':'broken-catalog','deadline':time.monotonic()+160}
        def model(system,user,schema,assets,**kwargs):
            seen.append((json.loads(user),schema));return final()
        engine.fallback=SimpleNamespace(generate=model)
        with patch.object(engine,'retrieve',return_value=retrieval),\
             patch.object(engine,'_navigation_context',side_effect=ValueError('damaged catalog')),\
             patch.object(engine,'_page_assets',return_value=[]):
            response=engine._chat('目标符号如何表示？',record)
        self.assertEqual(response['status'],'answered')
        self.assertEqual(seen[0][0]['evidence'][0]['text'],'已有完整说明。')
        self.assertEqual(seen[0][0]['navigation']['lookups_remaining'],0)
        choices=seen[0][1]['properties']['decision']['anyOf']
        self.assertEqual({r['properties']['action']['enum'][0] for r in choices},{'answer'})
        self.assertIn('damaged catalog',record['bounded_reader']['navigation_error'])

    def test_short_remaining_budget_requires_answer_instead_of_unfinishable_lookup(self):
        engine,retrieval=self.engine();seen=[]
        def model(system,user,schema,assets,**kwargs):
            seen.append((json.loads(user),schema));return final()
        engine.fallback=SimpleNamespace(generate=model)
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            result=engine._chat('目标符号如何表示？',{'trace_id':'short-budget','deadline':time.monotonic()+90})
        choices=seen[0][1]['properties']['decision']['anyOf']
        self.assertEqual({r['properties']['action']['enum'][0] for r in choices},{'answer'})
        self.assertEqual(seen[0][0]['navigation']['lookups_remaining'],0)
        self.assertEqual(result['status'],'answered')

    def test_cancellation_during_navigation_does_not_become_an_online_retry(self):
        from localmm_rag.cancellation import RequestCancelled
        engine,retrieval=self.engine();record={'trace_id':'cancel-catalog','deadline':time.monotonic()+160}
        engine.fallback=SimpleNamespace(generate=Mock(side_effect=AssertionError('Cancelled request must exit')))
        with patch.object(engine,'retrieve',return_value=retrieval),\
             patch.object(engine,'_navigation_context',side_effect=RequestCancelled('stop')):
            with self.assertRaises(RequestCancelled):engine._chat('目标符号如何表示？',record)
        self.assertNotIn('generation',record)

    def test_initial_navigation_locates_late_query_terms_without_clipping_evidence(self):
        # Regression: initial() used to ignore the question and show only the
        # first 260 characters, even when the actual match was later on page.
        engine,retrieval=self.engine();seen=[]
        late='开头导航噪声。'*90+'目标符号来自高空观测。'
        engine.index.chunks['c2'].update(text=late,semantic_text=late)
        def model(system,user,schema,assets,**kwargs):
            seen.append(json.loads(user));return final()
        engine.fallback=SimpleNamespace(generate=model)
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            response=engine._chat('目标符号如何表示？',{'trace_id':'query-preview','deadline':time.monotonic()+160})
        clue=next(c for c in seen[0]['navigation']['clues'] if c['pdf_page']==2)
        self.assertIn('目标符号来自高空观测',clue['preview'])
        self.assertEqual(seen[0]['evidence'][0]['text'],'已有完整说明。')
        self.assertEqual(response['status'],'answered')

    def test_failed_online_attempt_is_retained_in_bounded_call_audit(self):
        engine,retrieval=self.engine();record={'trace_id':'quota','deadline':time.monotonic()+160}
        error=RuntimeError('provider refused');error.codex_trace={'failure_kind':'usage_limit','requires_network':True}
        engine.fallback=SimpleNamespace(generate=Mock(side_effect=error))
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            with self.assertRaises(RuntimeError):engine._chat('目标符号如何表示？',record)
        self.assertEqual(len(record['bounded_reader']['calls']),1)
        self.assertEqual(record['bounded_reader']['calls'][0]['failure_kind'],'usage_limit')

    def test_rebinding_does_not_borrow_same_numbered_page_from_another_book_version(self):
        bundle=[{'id':'E1','book_ref':'north@v1','pdf_pages':[1,1]},
            {'id':'E2','book_ref':'south@v1','pdf_pages':[1,1]},
            {'id':'E3','book_ref':'north@v2','pdf_pages':[1,1]},
            {'id':'E4','source_kind':'user_upload'}]
        assets=bind_page_evidence([{'book_ref':'north@v1','pdf_page':1},{'pdf_page':1}],bundle,True)
        self.assertEqual(assets[0]['evidence_ids'],['E1'])
        self.assertEqual(assets[1]['evidence_ids'],[])

    def test_read_text_rebinds_existing_image_to_new_same_page_evidence(self):
        engine,retrieval=self.engine();calls=[]
        def model(system,user,schema,assets,**kwargs):
            body=json.loads(user);calls.append(body)
            if len(calls)==1:
                clue=next(c for c in body['navigation']['clues'] if c['pdf_page']==1)
                return {'content':json.dumps({'decision':{'action':'read_text','clue_ids':[clue['id']]}})}
            return final(('E1','E2'))
        engine.fallback=SimpleNamespace(generate=model)
        image={'pdf_page':1,'sha256':'c'*64,'path':'private.png','evidence_ids':['E1']}
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[image]):
            response=engine._chat('目标符号如何表示？',{'trace_id':'rebind','deadline':time.monotonic()+160})
        self.assertEqual(calls[-1]['evidence'][1]['attached_pdf_pages'],[1])
        self.assertEqual(response['sources'][0]['attached_pdf_pages'],[1])

    def test_real_page_binding_skips_user_evidence_without_pdf_pages(self):
        engine,_=self.engine()
        with tempfile.TemporaryDirectory() as directory:
            engine.work_root=Path(directory);engine.pdf=Path(directory)/'source.pdf';engine.pdf_sha='a'*64;engine.assets={}
            image=Path(directory)/'page.png';image.write_bytes(b'authored page');sha=hashlib.sha256(image.read_bytes()).hexdigest()
            bundle=[{'id':'E1','pdf_pages':[2,2]},{'id':'E2','source_kind':'user_upload','attachment_id':'b'*32}]
            with patch('localmm_rag.engine.rendered_page',return_value=(image,{'pdf_page':2,'sha256':sha})):
                assets=engine._render_pages([2],bundle)
            self.assertEqual(assets[0]['evidence_ids'],['E1'])

    def test_invalid_retrieval_mode_rejected_before_runtime_loading(self):
        with self.assertRaisesRegex(ValueError,'retrieval mode'):RagEngine('unused',codex_retrieval_mode='other')
        from localmm_rag.library_bootstrap import create_library_engine
        with self.assertRaisesRegex(ValueError,'retrieval mode'):
            create_library_engine('unused',reranker_path='unused',codex_retrieval_mode='other')

    def engine(self):
        engine,retrieval=fixture();engine.codex_retrieval_mode='bounded_v1'
        return engine,retrieval

    def test_direct_answer_uses_one_call_and_does_not_run_legacy_selection(self):
        engine,retrieval=self.engine();seen=[]
        def model(system,user,schema,assets,**kwargs):seen.append(json.loads(user));return final()
        engine.fallback=SimpleNamespace(generate=model)
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]),patch.object(engine,'_prepare_rescue',side_effect=AssertionError('No fixed selection')):
            response=engine._chat('目标符号如何表示？',{'trace_id':'direct','deadline':time.monotonic()+160})
        self.assertEqual(response['status'],'answered');self.assertEqual(len(seen),1)
        self.assertNotIn('chapter_outline',seen[0]['navigation'])
        self.assertEqual(seen[0]['evidence'][0]['text'],'已有完整说明。')

    def test_read_text_appends_full_evidence_without_overwriting_existing_ids(self):
        engine,retrieval=self.engine();calls=[]
        def model(system,user,schema,assets,**kwargs):
            body=json.loads(user);calls.append(body)
            if len(calls)==1:
                clue=next(c for c in body['navigation']['clues'] if c['pdf_page']==2)
                return {'content':json.dumps({'decision':{'action':'read_text','clue_ids':[clue['id']]}})}
            return final(('E1','E2'))
        engine.fallback=SimpleNamespace(generate=model);record={'trace_id':'read','deadline':time.monotonic()+160}
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            response=engine._chat('目标符号如何表示？',record)
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[-1]['evidence'][0]['id'],'E1')
        self.assertIn('目标符号为实线。',calls[-1]['evidence'][1]['text'])
        self.assertEqual(response['sources'][0]['id'],'E2')
        self.assertEqual(record['bounded_reader']['actions'][0]['action'],'read_text')

    def test_invented_lookup_is_not_executed_or_retried(self):
        engine,retrieval=self.engine()
        model=Mock(return_value={'content':json.dumps({'decision':{'action':'read_pages','clue_ids':['../../secrets']}})})
        engine.fallback=SimpleNamespace(generate=model)
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]),patch.object(engine,'_render_pages') as render:
            with self.assertRaises(ValueError):engine._chat('目标符号如何表示？',{'trace_id':'bad','deadline':time.monotonic()+160})
        self.assertEqual(model.call_count,1);render.assert_not_called()

    def test_simple_text_question_stays_local(self):
        engine,retrieval=self.engine()
        engine.generator=SimpleNamespace(model='local',generate=Mock(return_value={'content':json.dumps({'status':'answered','claims':[{'text':'教材定义','evidence_ids':['E1']}]})}))
        engine.fallback=SimpleNamespace(generate=Mock(side_effect=AssertionError('Local text should stay local')))
        with patch.object(engine,'retrieve',return_value=retrieval):
            response=engine._chat('这个概念是什么？',{'trace_id':'text','deadline':time.monotonic()+160})
        self.assertEqual(response['answered_by']['backend'],'local');engine.fallback.generate.assert_not_called()

    def test_user_image_ids_survive_book_page_lookup_and_final_image_manifest(self):
        engine,retrieval=self.engine();calls=[]
        def model(system,user,schema,assets,**kwargs):
            body=json.loads(user);calls.append((body,assets))
            if len(calls)==1:
                clue=next(c for c in body['navigation']['clues'] if c['pdf_page']==2)
                return {'content':json.dumps({'decision':{'action':'read_pages','clue_ids':[clue['id']]}})}
            return final(('E1','E2','E3'))
        engine.fallback=SimpleNamespace(generate=model)
        image={'pdf_page':2,'sha256':'c'*64,'path':'private-page.png','evidence_ids':['E3']}
        record={'trace_id':'images','deadline':time.monotonic()+160,'attachments_input':[asset()]}
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]),patch.object(engine,'_render_pages',return_value=[image]):
            response=engine._chat('请解释图中变化',record)
        self.assertEqual(calls[-1][0]['evidence'][1]['source_kind'],'user_upload')
        self.assertEqual(calls[-1][0]['actual_page_attachments'][0]['attachment_number'],2)
        self.assertEqual(calls[-1][1][0]['source_kind'],'user_upload')
        self.assertEqual(response['sources'][0]['attached_pdf_pages'],[2])

    def test_repeated_lookup_stops_after_three_calls_without_delivering_intermediate_text(self):
        engine,retrieval=self.engine();counter=[]
        def model(*args,**kwargs):
            counter.append(True);return {'content':json.dumps({'decision':{'action':'search','query':'目标符号'}})}
        engine.fallback=SimpleNamespace(generate=model)
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            with self.assertRaises(TimeoutError):engine._chat('目标符号如何表示？',{'trace_id':'budget','deadline':time.monotonic()+160})
        self.assertEqual(len(counter),3)

if __name__=='__main__':unittest.main()
