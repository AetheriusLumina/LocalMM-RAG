"""User choices are validated against the official visible model catalog."""
import json
import importlib.util
import inspect
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag import codex_fallback
from localmm_rag.engine import requires_visual
from localmm_rag.engine import RagEngine
from localmm_rag.server import parse_question


class CodexControlsTests(unittest.TestCase):
    def test_direction_followup_requires_no_pixels_without_visual_referent(self):
        from unittest.mock import Mock
        original = '那它和近地面实际风为什么会有夹角？实际风会朝哪一边偏，为什么？'
        resolved = '实际风与地转风存在夹角的原因是什么？实际风会朝哪一边偏转，为什么？'
        self.assertFalse(requires_visual(original))
        self.assertFalse(requires_visual(resolved))
        for query in ('这个箭头朝哪边？', '风羽朝哪边？', '图中近地面风朝哪一边偏？',
                      '锋面线朝哪边？', '请核对原图：实际风朝哪边偏？'):
            self.assertTrue(requires_visual(query), query)
        engine = RagEngine.__new__(RagEngine)
        engine.annotations = {}
        engine.index = SimpleNamespace(chunks={'c': {
            'chunk_id': 'c', 'pdf_page_start': 1, 'pdf_page_end': 1,
            'semantic_text': '近地面摩擦使实际风跨等压线偏向低压。', 'image_paths': [],
        }})
        engine.generator = SimpleNamespace(model='fixture-local', generate=Mock(return_value={
            'content': json.dumps({'status': 'answered', 'claims': [
                {'text': '近地面有摩擦时，实际风可偏向低压。', 'evidence_ids': ['E1']},
            ]}),
        }))
        engine.fallback = SimpleNamespace(generate=Mock(side_effect=AssertionError('No visual request')))
        with (patch('localmm_rag.engine.resolve_question', return_value=resolved),
              patch.object(engine, 'retrieve', return_value={'selected_ids': ['c'], 'plan': {}})):
            reply = engine._chat(original, {'trace_id': 'direction-followup', 'conversation_input': {}})
        self.assertEqual(reply['answered_by']['backend'], 'local')
        self.assertEqual(engine.generator.generate.call_count, 1)
        engine.fallback.generate.assert_not_called()

    def test_conceptual_chart_mentions_do_not_require_pixels(self):
        for query in ['天气图上常说的热成风，是另一股实际吹着的风吗？它和一般的风是什么关系？',
                      '图中提到的相对湿度是什么意思？',
                      '图里常提的涡度这个概念是什么？',
                      '图中提到的比湿是什么意思？图上提到的相对湿度又是什么？',
                      '这个线性关系是什么意思？']:
            self.assertFalse(requires_visual(query),query)

    def test_chart_concept_exception_cannot_hide_actual_visual_requests(self):
        for query in ['图上是什么？','图里这片空白是什么意思？',
                      '天气图上常说的热成风是什么？请解释这张图。',
                      '图中提到的蓝色三角形符号是什么意思？',
                      '图上常说的热成风是什么？请核对原页。',
                      '图里提到的式1.55各项是什么意思？',
                      '图中提到的相对湿度是什么意思，红色线型怎么读？',
                      '图上常说的热成风是什么意思？这条箭头指哪里？',
                      '图中提到的相对湿度是什么意思？请解释图里这个区域。',
                      '图上常说的热成风是什么意思？图中右上角的风速是多少？',
                      '图上常说的热成风是什么意思？图里高压中心在什么位置？',
                      '图上常说的热成风是什么意思？图里范围是什么形状？',
                      '图上常说的热成风是什么意思？右上角的风速是多少？',
                      '图中提到的相对湿度是什么意思？左下角的数值是多少？',
                      '图上常说的热成风是什么意思？这块区域的面积有多大？',
                      '图上常说的热成风是什么意思？这两张图有什么差别？',
                      '图中提到的相对湿度是什么意思？请解释第2张图。',
                      '图上常说的热成风是什么意思？附件里的数据怎么看？']:
            self.assertTrue(requires_visual(query),query)

    def test_natural_chart_concept_runs_one_local_answer_and_no_cloud(self):
        from unittest.mock import Mock
        for online in (True,False):
            engine=RagEngine.__new__(RagEngine);engine.annotations={}
            engine.index=SimpleNamespace(chunks={'c':{'chunk_id':'c','pdf_page_start':1,'pdf_page_end':1,
                'semantic_text':'热成风是地转风随高度的改变量。','image_paths':[]}})
            engine.generator=SimpleNamespace(model='fixture-local',generate=Mock(return_value={'content':json.dumps({
                'status':'answered','claims':[{'text':'这里解释的是术语概念。','evidence_ids':['E1']}]})}))
            engine.fallback=SimpleNamespace(generate=Mock(side_effect=AssertionError('Concept must stay local')))
            record={'trace_id':'chart-concept','allow_codex':online}
            with patch.object(engine,'retrieve',return_value={'selected_ids':['c'],'plan':{}}),patch.object(engine,'_page_assets',return_value=[]):
                reply=engine._chat('天气图上常说的热成风，是另一股实际吹着的风吗？它和一般的风是什么关系？',record)
            self.assertEqual(reply['answered_by']['backend'],'local')
            self.assertEqual(engine.generator.generate.call_count,1);engine.fallback.generate.assert_not_called()

    def test_current_image_keeps_visual_priority_for_a_chart_concept_question(self):
        from unittest.mock import Mock
        from test_rescue_engine import fixture
        from test_attachment_engine import asset
        engine,retrieval=fixture()
        engine.generator=SimpleNamespace(model='fixture-local',generate=Mock(side_effect=AssertionError('Text-only model cannot read actual image')))
        engine.fallback=SimpleNamespace(generate=Mock(side_effect=AssertionError('Explicit online control disabled')))
        with patch.object(engine,'retrieve',return_value=retrieval):
            reply=engine._chat('图中提到的相对湿度是什么意思？',{'trace_id':'image-concept','allow_codex':False,'attachments_input':[asset()]})
        self.assertEqual(reply['status'],'insufficient');engine.generator.generate.assert_not_called()

    def test_conceptual_chart_mention_does_not_suppress_explicit_inference_review(self):
        from unittest.mock import Mock
        from test_rescue_engine import fixture,answer
        engine,retrieval=fixture();engine.rescue_navigation=False
        engine.generator=SimpleNamespace(model='fixture-local',generate=Mock(side_effect=AssertionError('Explicit inference review should use reviewer')))
        engine.fallback=SimpleNamespace(generate=Mock(return_value=answer()))
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            reply=engine._chat('图上常说的热成风是什么意思？能否仅凭它证明冷锋已经过境？',{'trace_id':'inference'})
        self.assertEqual(reply['answered_by']['backend'],'codex');engine.generator.generate.assert_not_called()

    def test_textual_norm_words_cannot_bypass_explicit_original_page_verification(self):
        for query in ['请核对图上的绘制规范是否正确？',
                      '请核对图上标注要求中的红色线型。',
                      '请查看教材第45页的绘图规范，并核对原页的线型。',
                      '图上的绘制规范是否正确？']:
            self.assertTrue(requires_visual(query),query)
    def test_textual_drawing_standards_and_explanations_do_not_force_pixels(self):
        for query in ['绘制等温线的业务规范中，0℃基准、温度间隔及线的两端标注有什么要求？',
                      '不活跃暖锋在卫星云图上没有云带，书中给出了哪些可能原因？',
                      '教材的等值线绘制规范有哪些要求？',
                      '天气图的标注规定是什么？',
                      '书中解释云图上云带断裂的原因是什么？']:
            self.assertFalse(requires_visual(query),query)
        for query in ['请核对图3.7的等温线绘制规范', '这张卫星云图上云带断裂的原因是什么？',
                      '图中绘制等温线的间隔是多少？']:
            self.assertTrue(requires_visual(query),query)
    def test_explicit_formula_reading_uses_original_pages_while_concepts_stay_local(self):
        for query in ['解释式1.55的各项含义', '比较公式（1.52）和式（1.54）保留的项',
                      '这条公式的积分上下限和正负号怎么读？']:
            self.assertTrue(requires_visual(query), query)
        for query in ['什么是p坐标系？', '解释热力学能量方程的概念', '为什么可以进行尺度分析？']:
            self.assertFalse(requires_visual(query), query)
    def test_valid_concept_answer_uses_local_model_even_with_codex_selection(self):
        engine=RagEngine.__new__(RagEngine)
        engine.index=SimpleNamespace(chunks={'c':{'chunk_id':'c','pdf_page_start':1,'pdf_page_end':1,
            'semantic_text':'相邻冷热空气的交界地带称为锋。','image_paths':[]}})
        engine.annotations={}
        engine.generator=SimpleNamespace(model='qwen3.5:9b',generate=lambda *a,**k:{'model':'qwen3.5:9b',
            'content':json.dumps({'status':'answered','claims':[
                {'text':'相邻冷热空气的交界地带称为锋。','evidence_ids':['E1']}]})})
        engine.fallback=SimpleNamespace(generate=lambda *a,**k:self.fail('A valid conceptual answer must stay local'))
        record={'trace_id':'test','codex_choice':{'model':'gpt-6-luna','reasoning_effort':'high'}}
        with patch.object(engine,'retrieve',return_value={'selected_ids':['c'],'plan':{}}):
            reply=engine._chat('什么是锋面？',record)
        self.assertFalse(reply['requires_network'])
        self.assertEqual(reply['answered_by']['model'],'qwen3.5:9b')
        self.assertIsNone(reply['answered_by']['reasoning_effort'])

    def test_simple_concepts_do_not_request_original_page_reading(self):
        for query in ['什么是冷锋？','解释等压线的概念','锋面有哪些类型？','冷锋与暖锋的区别是什么？','什么是风向？',
                      '天气图是什么？','红外辐射的定义是什么？']:
            self.assertFalse(requires_visual(query),query)

    def test_requested_printed_page_labels_use_pixels_but_page_concepts_stay_local(self):
        for query in ['请注明PDF页和印刷页。','PDF第45页对应印刷哪一页？','这段话的印刷页码是多少？']:
            self.assertTrue(requires_visual(query),query)
        for query in ['印刷页码和PDF页码有什么区别？','解释印刷页码的概念']:
            self.assertFalse(requires_visual(query),query)

    def test_actual_symbol_details_still_need_page_reading(self):
        for query in ['图中冷锋如何画？','红蓝线表示什么？','什么是图里这个半圆符号？','如何在天气图上标出空气不稳定能量和整层水汽含量？',
                      '解释教材图2.3','图2.3的含义是什么？','表8.1里PWAT的线型是什么？',
                      '解释这幅天气图','解释下面的天气图','附图的含义是什么？']:
            self.assertTrue(requires_visual(query),query)

    def test_request_choice_is_not_discarded_by_adapter(self):
        # The old parser remains backward compatible; the new parser keeps config.
        from localmm_rag import server
        parser=getattr(server,'parse_request',None)
        self.assertIsNotNone(parser,'The HTTP adapter must keep the per-message Codex config')
        self.assertEqual(parser(b'{"query":"a","codex":{"model":"gpt-6-luna","reasoning_effort":"high"}}'),
                         ('a',{'model':'gpt-6-luna','reasoning_effort':'high'},True))
        self.assertEqual(parse_question(b'{"query":"a"}'),'a')
        for codex in [[],{}, {'model':'gpt-6-luna'}, {'model':'x','reasoning_effort':4}]:
            with self.assertRaises(ValueError):parser(json.dumps({'query':'a','codex':codex}).encode())

    def test_browser_simple_posts_cannot_trigger_model_work(self):
        from localmm_rag.server import parse_request
        self.assertIn('content_type',inspect.signature(parse_request).parameters)
        body=b'{"query":"a"}'
        self.assertEqual(parse_request(body,content_type='application/json; charset=utf-8'),('a',None,True))
        for media,origin in [('text/plain',None),('application/x-www-form-urlencoded',None),
                             ('application/json','null'),('application/json','http://unrelated.local')]:
            with self.assertRaises(ValueError):parse_request(body,content_type=media,origin=origin)

    def test_offline_visual_request_never_uses_a_default_codex_model(self):
        engine=RagEngine.__new__(RagEngine)
        engine.index=SimpleNamespace(chunks={'c':{'chunk_id':'c','pdf_page_start':1,'pdf_page_end':1,
            'semantic_text':'教材说明','image_paths':[]}});engine.annotations={}
        engine.generator=SimpleNamespace(model='qwen3.5:9b',generate=lambda *a,**k:self.fail('Pixels were not supplied to the local model'))
        engine.fallback=SimpleNamespace(generate=lambda *a,**k:self.fail('Online fallback must be disabled'))
        with patch.object(engine,'retrieve',return_value={'selected_ids':['c'],'plan':{}}),patch.object(engine,'_page_assets',return_value=[]):
            reply=engine._chat('解释图2.3',{'trace_id':'test','allow_codex':False})
        self.assertFalse(reply['requires_network'])
        self.assertEqual(reply['answered_by']['backend'],'system')
        self.assertIn('未执行在线补救',reply['answer'])

    def test_command_uses_both_selected_values_without_changing_sandbox(self):
        self.assertIn('choice',inspect.signature(codex_fallback.codex_command).parameters)
        command=codex_fallback.codex_command('/mnt/d/job','/mnt/d/schema','/mnt/d/answer',[],
            choice={'model':'gpt-6-luna','reasoning_effort':'high'})
        self.assertEqual(command[command.index('--model')+1],'gpt-6-luna')
        self.assertIn('model_reasoning_effort="high"',command)
        self.assertIn('read-only',command)

    def test_unknown_model_or_unsupported_effort_is_rejected(self):
        self.assertIsNotNone(importlib.util.find_spec('localmm_rag.codex_catalog'))
        from localmm_rag import codex_catalog
        data={'data':[{'id':'luna','model':'gpt-6-luna','displayName':'Luna',
            'defaultReasoningEffort':'medium','supportedReasoningEfforts':[
                {'reasoningEffort':'low','description':'Fast'}, {'reasoningEffort':'medium','description':'Default'},
                {'reasoningEffort':'high','description':'Deeper'}], 'inputModalities':['text','image'],'isDefault':False,
            'hidden':False,'privateInstruction':'never expose'}], 'nextCursor':None}
        catalog=codex_catalog.CodexCatalog(Path('.'))
        # The network/process boundary is substituted, not the catalog behavior.
        catalog._fetch=lambda: data
        public=catalog.get()
        self.assertNotIn('privateInstruction',public['data'][0])
        self.assertFalse(public['inference_verified'])
        self.assertEqual(catalog.resolve({'model':'gpt-6-luna','reasoning_effort':'high'}),
                         {'model':'gpt-6-luna','reasoning_effort':'high'})
        for choice in [{'model':'gpt-6-luna','reasoning_effort':'ultra'},
                       {'model':'hidden-model','reasoning_effort':'high'}]:
            with self.assertRaises(ValueError):catalog.resolve(choice)

    def test_hidden_models_do_not_enter_public_catalog(self):
        self.assertIsNotNone(importlib.util.find_spec('localmm_rag.codex_catalog'))
        from localmm_rag import codex_catalog
        catalog=codex_catalog.CodexCatalog(Path('.'))
        catalog._fetch=lambda:{'data':[{'hidden':True,'model':'internal'}]}
        with self.assertRaises(RuntimeError):catalog.get()


if __name__=='__main__':unittest.main()
