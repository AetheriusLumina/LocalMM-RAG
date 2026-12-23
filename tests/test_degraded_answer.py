"""Provider failures must preserve useful local work without inventing support."""
import hashlib
import json
import time
from types import SimpleNamespace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from localmm_rag.engine import RagEngine
from localmm_rag.cancellation import RequestCancelled
from localmm_rag.runtime_process import RuntimeExitUnconfirmed


class DegradedAnswerTests(unittest.TestCase):
    def engine(self):
        engine=RagEngine.__new__(RagEngine)
        engine.generator=SimpleNamespace(model='fixture9b',generate=Mock(return_value={
            'content':json.dumps({'status':'answered','claims':[{
                'text':'这只能提供分析线索，不能单凭它确认锋面。','evidence_ids':['E1']}]})}))
        return engine

    def record(self):
        return {'trace_id':'outage','query':'能否仅凭风向随高度逆转就确定冷锋已经过境？',
            'deadline':time.monotonic()+60,'evidence':[{'id':'E1','chunk_id':'c',
                'text':'风随高度的变化可提供平流线索，还应结合其他资料。',
                'pdf_pages':[10,10],'image_paths':[]}],
            'local_context':{'evidence_ids':['E1']},'answer_attempts':[],
            'local_generation_skipped':'requested_inference_audit',
            'codex_failure':{'failure_kind':'usage_limit','requires_network':True}}

    def test_quota_failure_after_skipped_local_gets_one_text_reply(self):
        engine=self.engine();record=self.record()
        reply=engine._degraded_delivery(record)
        self.assertEqual(engine.generator.generate.call_count,1)
        self.assertEqual(reply['status'],'partial')
        self.assertEqual(reply['answered_by']['backend'],'local')
        self.assertEqual(reply['visual_status'],'not_verified')
        self.assertIn('额度',reply['answer']);self.assertIn('[E1]',reply['answer'])
        call=engine.generator.generate.call_args
        self.assertEqual(call.kwargs['deadline'],record['deadline'])
        self.assertNotIn('images',call.kwargs)
        self.assertIn('仅提供文字',call.args[0])

    def test_transport_failure_and_timeout_get_same_bounded_local_opportunity(self):
        for failure in ({'failure_kind':'timeout','requires_network':True},
            {'failure_kind':'unknown','requires_network':True,
             'transport_diagnostics':{'reconnect_events':1}},
            {'failure_kind':'unknown','requires_network':True,
             'transport_diagnostics':{'stream_disconnected_events':1}}):
            with self.subTest(failure=failure):
                engine=self.engine();record=self.record();record['codex_failure']=failure
                reply=engine._degraded_delivery(record)
                self.assertEqual(reply['answered_by']['backend'],'local')
                self.assertEqual(engine.generator.generate.call_count,1)

    def test_prior_canonical_answer_from_bounded_route_is_reused(self):
        engine=self.engine();record=self.record()
        record['local_answer_before_online']={'status':'partial','answer':'已有可靠部分 [E1]','evidence_ids':['E1']}
        record['answer_attempts']=[{'content':'old private raw output'}]
        reply=engine._degraded_delivery(record)
        self.assertIn('已有可靠部分',reply['answer']);self.assertEqual(reply['status'],'partial')
        engine.generator.generate.assert_not_called()

    def test_degraded_formula_is_rendered_and_links_only_its_cited_source(self):
        engine=self.engine();record=self.record()
        inline=r'局部关系是 $V=\frac{a}{b}$。 [E1]'
        record['local_answer_before_online']={'status':'partial','answer':inline,'evidence_ids':['E1']}
        record['evidence'].append({**record['evidence'][0],'id':'E2','chunk_id':'c2','pdf_pages':[11,11]})
        engine.index=SimpleNamespace(chunks={})
        for cid, page, formula in [('c',10,r'V=\frac{a}{b}'),('c2',11,'Q=b')]:
            engine.index.chunks[cid]={'chunk_id':cid,'text':formula,'source_blocks':[
                {'type':'equation','pdf_page':page,'text_sha256':hashlib.sha256(formula.encode()).hexdigest()}]}
        response=engine._degraded_delivery(record)
        self.assertIn(r'\(V=\frac{a}{b}\)',response['answer'])
        self.assertIn(r'\(V=\frac{a}{b}\)',response['_study_body'])
        self.assertEqual(record['local_answer_before_online']['answer'],inline)
        formulas=response['supplements']['formulas']
        self.assertEqual([f['evidence_id'] for f in formulas],['E1'])
        self.assertTrue(formulas[0]['source_url'].endswith('#page=10'))
        self.assertFalse(formulas[0]['visually_verified'])
        self.assertEqual(response['visual_status'],'not_verified')
        self.assertEqual(response['status'],'partial')
        engine.generator.generate.assert_not_called()

    def test_previous_failed_local_attempts_are_not_silently_retried(self):
        engine=self.engine();record=self.record();record['answer_attempts']=[{'content':'bad JSON'}]
        reply=engine._degraded_delivery(record)
        self.assertEqual(reply['status'],'insufficient');engine.generator.generate.assert_not_called()

    def test_no_text_source_or_expired_budget_does_not_generate(self):
        for change in ({'evidence':[]},{'deadline':time.monotonic()-1},
                       {'local_context':{'evidence_ids':[]}}):
            engine=self.engine();record=self.record();record.update(change)
            reply=engine._degraded_delivery(record)
            self.assertEqual(reply['status'],'insufficient');engine.generator.generate.assert_not_called()

    def test_image_only_evidence_is_not_presented_as_local_vision(self):
        engine=self.engine();record=self.record()
        record['evidence'][0].update(source_kind='user_upload',attachment_id='a'*32,filename='weather.png')
        reply=engine._degraded_delivery(record)
        engine.generator.generate.assert_not_called();self.assertEqual(reply['status'],'insufficient')

    def test_unknown_source_or_schema_failure_is_not_network_outage(self):
        engine=self.engine();record=self.record();record['codex_failure']={'failure_kind':'unknown'}
        reply=engine._degraded_delivery(record)
        engine.generator.generate.assert_not_called();self.assertEqual(reply['status'],'insufficient')

    def test_new_bad_local_json_is_retained_but_never_delivered(self):
        engine=self.engine();record=self.record();engine.generator.generate.return_value={'content':'private bad JSON'}
        reply=engine._degraded_delivery(record)
        self.assertEqual(engine.generator.generate.call_count,1)
        self.assertEqual(reply['status'],'insufficient');self.assertNotIn('private bad JSON',reply['answer'])
        self.assertEqual(record['degraded_local']['attempt']['content'],'private bad JSON')

    def test_cancel_and_unconfirmed_exit_in_local_fallback_propagate(self):
        for error in (RequestCancelled('cancelled'),RuntimeExitUnconfirmed('unknown exit')):
            engine=self.engine();engine.generator.generate.side_effect=error
            with self.assertRaises(type(error)):engine._degraded_delivery(self.record())

    def test_chat_keeps_actual_provider_failure_and_fallback_trace(self):
        engine=self.engine();engine.runtime_identity={};engine.trace_dir=Path('unused')
        engine.time_budget=120
        def failed(query,record):
            old_deadline=record['deadline'];record.update(self.record());record['deadline']=old_deadline
            error=RuntimeError('private provider account');error.codex_trace=record.pop('codex_failure');raise error
        engine._chat=failed
        with patch('localmm_rag.engine.write_json') as saved:
            reply=engine.chat('能否确定冷锋已经过境？')
        trace=saved.call_args.args[1]
        self.assertEqual(trace['status'],'degraded');self.assertIn('codex_failure',trace)
        self.assertIn('degraded_local',trace);self.assertEqual(reply['answered_by']['backend'],'local')
        self.assertNotIn('private provider account',reply['answer'])

    def test_query_text_does_not_override_the_online_control(self):
        engine=RagEngine.__new__(RagEngine);engine.library_only=True;engine.book_profiles={}
        engine.public_lookup_enabled=False
        record={'trace_id':'scope','allow_codex':True}
        engine._chat('旧提示中写了“禁止上网”，这是什么意思？',record)
        self.assertTrue(record['allow_codex'])
        self.assertNotIn('network_suppressed_by_current_question',record)

    def test_real_routing_skips_initial_local_then_recovers_on_quota(self):
        engine=self.engine();engine.runtime_identity={};engine.trace_dir=Path('unused');engine.annotations={}
        engine.index=SimpleNamespace(chunks={'c':{'chunk_id':'c','semantic_text':'仅凭风向转变不能判定锋面。',
            'pdf_page_start':1,'pdf_page_end':1,'image_paths':[]}})
        engine.retrieve=Mock(return_value={'selected_ids':['c'],'plan':{},'reference_edges':[]})
        error=RuntimeError('provider refusal');error.codex_trace={'failure_kind':'usage_limit','requires_network':True}
        engine.fallback=SimpleNamespace(generate=Mock(side_effect=error))
        with patch.object(engine,'_page_assets',return_value=[]),patch('localmm_rag.engine.write_json') as saved:
            reply=engine.chat('能否仅凭风向随高度逆转就确定冷锋已经过境？')
        self.assertEqual(engine.fallback.generate.call_count,1)
        self.assertEqual(engine.generator.generate.call_count,1)
        self.assertEqual(reply['answered_by']['backend'],'local')
        self.assertEqual(saved.call_args.args[1]['local_generation_skipped'],'requested_inference_audit')

    def test_selection_transport_failure_does_not_launch_second_online_turn(self):
        from test_rescue_engine import fixture
        engine,retrieval=fixture()
        record={'trace_id':'selection','deadline':time.monotonic()+160}
        error=RuntimeError('disconnected');error.codex_trace={'failure_kind':'unknown',
            'transport_diagnostics':{'stream_disconnected_events':1}}
        engine.fallback=SimpleNamespace(generate=Mock(side_effect=error))
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            with self.assertRaises(RuntimeError):engine._chat('目标符号如何表示？',record)
        self.assertEqual(engine.fallback.generate.call_count,1)

    def test_online_failure_without_any_book_evidence_still_explains_gap(self):
        engine=self.engine();engine.runtime_identity={};engine.trace_dir=Path('unused')
        def failed(query,record):
            record['evidence']=[]
            error=RuntimeError('private provider error');error.codex_trace={'failure_kind':'usage_limit','requires_network':True};raise error
        engine._chat=failed
        with patch('localmm_rag.engine.write_json'):
            reply=engine.chat('此问题是否有答案？')
        self.assertEqual(reply['status'],'insufficient');self.assertEqual(reply['sources'],[])
        self.assertIn('没有取得足够',reply['answer']);self.assertIn('额度',reply['answer'])
        engine.generator.generate.assert_not_called()

    def test_new_complete_page_text_from_reader_remains_usable_after_outage(self):
        engine=self.engine();record=self.record()
        full=record['evidence'][0].copy();full.update(content_type='page',source_chunk_ids=['c'])
        record.update(evidence=[],local_context={'evidence_ids':[]},codex_evidence=[full])
        reply=engine._degraded_delivery(record)
        self.assertEqual(engine.generator.generate.call_count,1)
        self.assertEqual(reply['answered_by']['backend'],'local')

    def test_terminal_connection_receipt_reaches_local_and_stops_selection_retry(self):
        import tempfile
        from localmm_rag.codex_fallback import provider_failure_kind
        from test_rescue_engine import fixture
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'events.jsonl'
            path.write_text(json.dumps({'type':'turn.failed','error':{'message':
                'error sending request: failed to connect to private provider'}}),encoding='utf-8')
            kind=provider_failure_kind(path,1)
        self.assertEqual(kind,'network')
        engine=self.engine();record=self.record();record['codex_failure']={'failure_kind':kind,'requires_network':True}
        self.assertEqual(engine._degraded_delivery(record)['answered_by']['backend'],'local')
        engine,retrieval=fixture();error=RuntimeError('transport failed');error.codex_trace={'failure_kind':kind,'requires_network':True}
        engine.fallback=SimpleNamespace(generate=Mock(side_effect=error))
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]):
            with self.assertRaises(RuntimeError):engine._chat('目标符号如何表示？',{'trace_id':'selection','deadline':time.monotonic()+160})
        self.assertEqual(engine.fallback.generate.call_count,1)

    def test_model_claims_and_completed_turn_are_not_terminal_network_failures(self):
        import tempfile
        from localmm_rag.codex_fallback import provider_failure_kind
        for events in ([{'type':'item.completed','item':{'type':'agent_message','text':'failed to connect'}}],
            [{'type':'turn.failed','error':{'code':'connection_error','message':'failed to connect'}},{'type':'turn.completed'}]):
            with tempfile.TemporaryDirectory() as directory:
                path=Path(directory)/'events.jsonl';path.write_text('\n'.join(json.dumps(e) for e in events),encoding='utf-8')
                self.assertEqual(provider_failure_kind(path,1),'unknown')

    def test_bounded_read_text_then_quota_delivers_new_page_text_locally(self):
        from test_rescue_engine import fixture
        engine,retrieval=fixture();engine.codex_retrieval_mode='bounded_v1'
        engine.runtime_identity={};engine.trace_dir=Path('unused');engine.time_budget=300
        retrieval['selected_ids']=[]
        engine.generator=self.engine().generator
        error=RuntimeError('provider refused');error.codex_trace={'failure_kind':'usage_limit','requires_network':True}
        seen=[]
        def provider(system,user,*args,**kwargs):
            seen.append(json.loads(user))
            if len(seen)>1:raise error
            clue=next(c for c in seen[0]['navigation']['clues'] if c['pdf_page']==2)
            return {'content':json.dumps({'decision':{'action':'read_text','clue_ids':[clue['id']]}})}
        engine.fallback=SimpleNamespace(generate=Mock(side_effect=provider))
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',return_value=[]),\
                patch('localmm_rag.engine.write_json') as saved:
            reply=engine.chat('目标符号如何表示？')
        self.assertEqual(engine.fallback.generate.call_count,2)
        self.assertEqual(engine.generator.generate.call_count,1)
        self.assertEqual(reply['answered_by']['backend'],'local')
        trace=saved.call_args.args[1]
        self.assertEqual(trace['bounded_reader']['actions'][0]['action'],'read_text')
        self.assertEqual(trace['evidence'],[])
        self.assertIn('目标符号为实线',engine.generator.generate.call_args.args[1])
