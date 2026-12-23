"""Read actual user originals first without changing ordinary text routing."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from test_rescue_engine import fixture,answer
from test_attachment_engine import asset
from localmm_rag.engine import RagEngine

class DirectUploadedImagesTests(unittest.TestCase):
    def prepare(self):
        engine,retrieval=fixture();engine.codex_retrieval_mode='legacy';engine.direct_uploaded_images=True
        return engine,retrieval
    def test_uploaded_original_is_in_the_first_call_and_complete_evidence_survives(self):
        engine,retrieval=self.prepare();calls=[]
        raw=json.loads(answer(('E1','E2'))['content'])
        def generate(system,user,schema,assets,**kwargs):
            calls.append((json.loads(user),assets))
            return {'content':json.dumps({'decision':{'action':'answer','result':raw}}),
                    'model':'operator-default','reasoning_effort':'high'}
        engine.fallback=SimpleNamespace(generate=generate)
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]),\
             patch.object(engine,'_prepare_rescue',side_effect=AssertionError('Must see originals before page selection')):
            record={'trace_id':'first-original','attachments_input':[asset()]}
            response=engine._chat('请比较这张图',record)
        self.assertEqual(len(calls),1);self.assertEqual(calls[0][1][0]['source_kind'],'user_upload')
        self.assertEqual(calls[0][1][0]['sha256'],asset()['sha256'])
        self.assertEqual(calls[0][0]['evidence'][0]['text'],'已有完整说明。')
        self.assertEqual(calls[0][0]['actual_user_image_attachments'][0]['attachment_number'],1)
        self.assertEqual(record['evidence_reading_route']['reason'],'uploaded_originals_first')
        self.assertEqual(response['answered_by']['backend'],'codex')
        self.assertIn('operator-default / high',response['answer'])
    def test_no_original_keeps_legacy_text_fallback(self):
        engine,retrieval=self.prepare();engine.rescue_navigation=False;seen=[]
        engine.fallback=SimpleNamespace(generate=lambda system,user,schema,assets,**kw:(seen.append(schema) or answer()))
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            record={'trace_id':'text-fallback'};response=engine._chat('目标符号如何表示？',record)
        self.assertEqual(response['status'],'answered');self.assertNotIn('decision',seen[0]['properties'])
        self.assertIn('evidence_reading_route',record)
        self.assertEqual(record['evidence_reading_route']['effective_mode'],'legacy')
    def test_plain_local_concept_does_not_call_codex(self):
        engine,retrieval=self.prepare()
        engine.generator=SimpleNamespace(model='local',generate=Mock(return_value={'content':json.dumps({'status':'answered','claims':[{'text':'概念定义','evidence_ids':['E1']}]})}))
        engine.fallback=SimpleNamespace(generate=Mock(side_effect=AssertionError('Local concept')))
        with patch.object(engine,'retrieve',return_value=retrieval):
            response=engine._chat('冷锋是什么？',{'trace_id':'local'})
        self.assertEqual(response['answered_by']['backend'],'local')
    def test_online_disabled_does_not_read_original_with_text_model(self):
        engine,retrieval=self.prepare();engine.fallback=SimpleNamespace(generate=Mock(side_effect=AssertionError('Offline')))
        engine.generator=SimpleNamespace(model='local',generate=Mock(side_effect=AssertionError('Text model cannot view image')))
        with patch.object(engine,'retrieve',return_value=retrieval):
            record={'trace_id':'offline','allow_codex':False,'attachments_input':[asset()]}
            result=engine._chat('请解释图像',record)
        self.assertEqual(result['visual_status'],'not_read');self.assertFalse(result['requires_network'])
    def test_switch_disabled_preserves_old_image_path(self):
        engine,retrieval=self.prepare();engine.direct_uploaded_images=False;engine.rescue_navigation=False;seen=[]
        engine.fallback=SimpleNamespace(generate=lambda system,user,schema,assets,**kw:(seen.append(schema) or answer(('E1','E2'))))
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            engine._chat('请解释图片',{'trace_id':'old','attachments_input':[asset()]})
        self.assertNotIn('decision',seen[0]['properties'])
    def test_invalid_bool_is_rejected_before_loading_models(self):
        try:
            with self.assertRaisesRegex(ValueError,'direct uploaded images'):RagEngine('unused',direct_uploaded_images='true')
        except TypeError:self.fail('Missing validated direct-image switch')

if __name__=='__main__':unittest.main()
