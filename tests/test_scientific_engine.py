"""Real engine/reader integration with only model and rendering replaced."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from test_rescue_engine import fixture,answer
from test_scientific_review import sample
from localmm_rag.engine import RagEngine

class ScientificEngineTests(unittest.TestCase):
    def test_legacy_and_bounded_render_scope_without_an_extra_call(self):
        for mode in ('legacy','bounded_v1'):
            with self.subTest(mode=mode):
                engine,retrieval=fixture();engine.scientific_review=True;engine.codex_retrieval_mode=mode;engine.rescue_navigation=False
                calls=[]
                raw=sample();raw['upstream_review']=json.loads(answer()['content'])['upstream_review']
                raw['scientific_review']['request_checks'].append({'requested_item':'判断降水','covered':False,'missing_inputs':['湿度观测']})
                def generate(system,user,schema,assets,**kwargs):
                    calls.append((system,schema))
                    value={'decision':{'action':'answer','result':raw}} if mode=='bounded_v1' else raw
                    return {'content':json.dumps(value,ensure_ascii=False)}
                engine.fallback=SimpleNamespace(generate=generate)
                record={'trace_id':'scope-test','allow_codex':True}
                with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
                    result=engine._chat('目标符号如何表示？',record)
                self.assertEqual(len(calls),1);self.assertEqual(result['status'],'partial')
                self.assertIn('北上东右',result['answer']);self.assertIn('湿度观测',result['answer'])
                self.assertEqual(record['scientific_status_guard']['model_status'],'answered')
                self.assertEqual(record['scientific_status_guard']['delivered_status'],'partial')
                self.assertIn('scientific_review',calls[0][0])

    def test_scientific_claim_cannot_borrow_an_evidence_id_judged_irrelevant(self):
        engine,retrieval=fixture();engine.scientific_review=True;engine.rescue_navigation=False
        raw=sample();raw['upstream_review']=json.loads(answer()['content'])['upstream_review']
        raw['upstream_review']['evidence_checks'][0]['usefulness']='irrelevant'
        engine.fallback=SimpleNamespace(generate=lambda *a,**kw:{'content':json.dumps(raw)})
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            with self.assertRaises(ValueError):engine._chat('目标符号如何表示？',{'trace_id':'bad-source'})

    def test_flag_does_not_route_a_simple_local_concept_to_online(self):
        engine,retrieval=fixture();engine.scientific_review=True
        seen=[]
        engine.generator=SimpleNamespace(model='local-test',generate=lambda *a,**kw:{'content':json.dumps({
            'status':'answered','claims':[{'text':'教材定义','evidence_ids':['E1']}]})})
        engine.fallback=SimpleNamespace(generate=lambda *a,**kw:seen.append(a))
        with patch.object(engine,'retrieve',return_value=retrieval):
            result=engine._chat('什么是冷锋？',{'trace_id':'local-test'})
        self.assertEqual(result['answered_by']['backend'],'local');self.assertEqual(seen,[])

    def test_invalid_flag_is_rejected_before_loading_models(self):
        with self.assertRaisesRegex(ValueError,'scientific review'):
            RagEngine('unused',scientific_review='true')
