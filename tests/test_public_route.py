import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from unittest.mock import patch

from localmm_rag.engine import RagEngine
from localmm_rag.public_chat import public_eligible

class PublicRouteTests(unittest.TestCase):
    def engine(self,enabled=True):
        engine=RagEngine.__new__(RagEngine);engine.library_only=True;engine.book_profiles={}
        engine.public_lookup_enabled=enabled;engine.annotations={};engine.index=SimpleNamespace(chunks={})
        answer={'status':'partial','claims':[{'text':'公开解释','source_ids':['W1']}],
          'sources':[{'id':'W1','title':'实际来源','url':'https://www.weather.gov/a','page_open_observed':True}],'images':[]}
        engine.fallback=SimpleNamespace(generate_public=Mock(return_value={'public_answer':answer,'model':'selected-model','reasoning_effort':'high'}))
        return engine

    def test_opt_in_empty_library_can_deliver_public_answer_without_local_book(self):
        engine=self.engine();record={'trace_id':'trial','allow_codex':True}
        reply=engine._chat('S波段和X波段有什么区别？',record)
        self.assertEqual(reply['sources'],[]);self.assertEqual(len(reply['web_sources']),1)
        self.assertEqual(reply['answered_by']['model'],'selected-model')
        self.assertIn('公开资料解释',reply['answer'])
        self.assertEqual(record['evidence'],[])
        self.assertEqual(engine.fallback.generate_public.call_count,1)

    def test_default_offline_and_strict_book_do_not_use_public_route(self):
        for enabled,online,query in ((False,True,'定义是什么？'),(True,False,'定义是什么？'),(True,True,'仅根据这本教材回答')):
            engine=self.engine(enabled)
            reply=engine._chat(query,{'trace_id':'test','allow_codex':online})
            self.assertEqual(reply['status'],'insufficient');engine.fallback.generate_public.assert_not_called()

    def test_strict_scope_phrases_never_make_public_call(self):
        for question in ('仅限教材内容回答：什么是暖平流？','只参考本书回答：什么是暖平流？'):
            engine=self.engine();reply=engine._chat(question,{'trace_id':'test','allow_codex':True})
            self.assertEqual(reply['status'],'insufficient');engine.fallback.generate_public.assert_not_called()

    def test_resolved_source_constraint_and_prior_user_scope_are_respected(self):
        for resolved,old_user in (('仅根据这本教材回答：暖平流怎样形成？','暖平流是什么？'),
                                  ('暖平流怎样形成？','只参考本书回答')):
            engine=self.engine();engine.generator=SimpleNamespace(generate=Mock(side_effect=AssertionError('No answer inference expected')))
            record={'trace_id':'scope','allow_codex':True,'conversation_input':{'messages':[
              {'role':'user','content':old_user},{'role':'assistant','content':'旧答，仅作背景'}],'omitted_messages':0}}
            with patch('localmm_rag.engine.resolve_question',return_value=resolved):reply=engine._chat('它怎样形成？',record)
            self.assertEqual(reply['status'],'insufficient');engine.fallback.generate_public.assert_not_called()

    def test_nonempty_candidates_without_local_supported_claim_are_not_sent_to_public(self):
        engine=self.engine();engine.library_only=False
        engine.index.chunks={'c':{'chunk_id':'c','semantic_text':'WEAK_PRIVATE_TEXT','pdf_page_start':1,'pdf_page_end':1,'image_paths':[]}}
        engine.retrieve=Mock(return_value={'selected_ids':['c'],'plan':{},'reference_edges':[]})
        engine.generator=SimpleNamespace(generate=Mock(return_value={'content':json.dumps({'status':'insufficient','claims':[{'text':'现有摘录不足','evidence_ids':[]}]})}))
        record={'trace_id':'trial','allow_codex':True}
        reply=engine._chat('S波段与X波段有何区别？',record)
        self.assertEqual(reply['answer_origin'],'public_web')
        self.assertIn('WEAK_PRIVATE_TEXT',record['evidence'][0]['text'])
        self.assertNotIn('WEAK_PRIVATE_TEXT',str(engine.fallback.generate_public.call_args))

    def test_nonempty_supported_partial_or_bad_json_not_treated_as_no_support(self):
        for answer in (None,{'status':'partial','evidence_ids':['E1']},{'status':'answered','evidence_ids':['E1']}):
            self.assertFalse(public_eligible('问题',enabled=True,online=True,has_evidence=True,local_answer=answer))
        self.assertTrue(public_eligible('问题',enabled=True,online=True,has_evidence=True,
            local_answer={'status':'insufficient','evidence_ids':[]}))

    def test_images_or_explicit_inference_review_keep_existing_path(self):
        self.assertFalse(public_eligible('这张图是什么意思',enabled=True,online=True,has_evidence=False,visual=True))
        self.assertFalse(public_eligible('能否据此判断',enabled=True,online=True,has_evidence=False,reasoning=True))

    def test_failed_public_lookup_delivers_gap_without_retry(self):
        engine=self.engine();engine.fallback.generate_public.side_effect=TimeoutError('private internal path')
        reply=engine._chat('问题',{'trace_id':'failed','allow_codex':True})
        self.assertEqual(reply['status'],'insufficient');self.assertNotIn('private internal path',reply['answer'])
        self.assertEqual(reply['answered_by']['backend'],'system')
        self.assertEqual(engine.fallback.generate_public.call_count,1)

    def test_public_connection_failure_is_not_mislabeled_as_source_validation_failure(self):
        engine=self.engine();error=RuntimeError('private provider address')
        error.codex_trace={'failure_kind':'network','requires_network':True}
        engine.fallback.generate_public.side_effect=error
        reply=engine._chat('体感温度为什么和气温不同？',{'trace_id':'network','allow_codex':True})
        self.assertIn('连接',reply['answer']);self.assertNotIn('private provider address',reply['answer'])
        self.assertEqual(engine.fallback.generate_public.call_count,1)
        self.assertEqual(reply['status'],'insufficient')

    def test_explicit_online_control_also_blocks_legacy_codex(self):
        engine=self.engine(False);engine.library_only=False
        engine.index.chunks={'c':{'chunk_id':'c','semantic_text':'原文','pdf_page_start':1,'pdf_page_end':1,'image_paths':[]}}
        engine.retrieve=Mock(return_value={'selected_ids':['c'],'plan':{},'reference_edges':[]})
        engine.generator=SimpleNamespace(model='fixture9b',generate=Mock(return_value={'content':json.dumps(
          {'status':'partial','claims':[{'text':'只完成部分解释','evidence_ids':['E1']}]})}))
        engine.fallback.generate=Mock(side_effect=AssertionError('Online control must win'))
        reply=engine._chat('S波段是什么？',{'trace_id':'online_control','allow_codex':False})
        self.assertEqual(reply['answered_by']['backend'],'local')
        engine.fallback.generate.assert_not_called();engine.fallback.generate_public.assert_not_called()
