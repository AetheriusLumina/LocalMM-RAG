"""Cancellation is a request capability and a control path, never an answer."""
import json
from pathlib import Path
import sys
import threading
import unittest
from io import BytesIO
from unittest.mock import patch,Mock
from contextlib import nullcontext
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.cancellation import (CancelRegistry, RequestCancelled, cancellation_scope,
    checkpoint, parse_cancel_control)
from localmm_rag.indexing import remaining_timeout

CONTROL={'request_id':'a'*32,'cancel_token':'b'*64}


class CancellationTests(unittest.TestCase):
    def test_strict_capability_shape(self):
        self.assertIsNone(parse_cancel_control(None))
        self.assertEqual(parse_cancel_control(CONTROL),CONTROL)
        for value in ({},[],{**CONTROL,'extra':1},{**CONTROL,'request_id':'../p'},
                      {**CONTROL,'cancel_token':'B'*64},{**CONTROL,'cancel_token':True}):
            with self.subTest(value=value),self.assertRaises(ValueError):parse_cancel_control(value)

    def test_cancel_before_start_survives_registration_and_reuse_is_rejected(self):
        registry=CancelRegistry()
        self.assertEqual(registry.cancel(CONTROL),'cancel_requested')
        token=registry.start(CONTROL)
        with self.assertRaises(RequestCancelled),cancellation_scope(token):checkpoint()
        registry.finish(token)
        with self.assertRaises(ValueError):registry.start(CONTROL)
        self.assertEqual(registry.cancel(CONTROL),'cancelled')

    def test_wrong_secret_cannot_cancel_or_replace_active_request(self):
        registry=CancelRegistry();token=registry.start(CONTROL)
        forged={**CONTROL,'cancel_token':'c'*64}
        with self.assertRaises(PermissionError):registry.cancel(forged)
        with self.assertRaises(PermissionError):registry.start(forged)
        with cancellation_scope(token):remaining_timeout()
        self.assertNotIn(CONTROL['cancel_token'],repr(token))

    def test_context_is_reset_and_isolated_between_threads(self):
        registry=CancelRegistry();token=registry.start(CONTROL);registry.cancel(CONTROL)
        results=[]
        with cancellation_scope(token):
            worker=threading.Thread(target=lambda:results.append(remaining_timeout()))
            worker.start();worker.join()
            with self.assertRaises(RequestCancelled):remaining_timeout()
        self.assertGreater(results[0],0);checkpoint()

    def test_finished_request_cannot_be_changed_into_cancellation(self):
        registry=CancelRegistry();token=registry.start(CONTROL);registry.finish(token)
        self.assertEqual(registry.cancel(CONTROL),'completed')

    def test_failed_trace_write_does_not_release_unsaved_audits(self):
        from localmm_rag.cancellation import retain_completed
        from localmm_rag.engine import RagEngine
        registry=CancelRegistry();token=registry.start(CONTROL)
        engine=RagEngine.__new__(RagEngine);engine.runtime_identity={};engine.trace_dir=Path('unused')
        def work(query,record):
            retain_completed({'stage':'source','text':'preserve'})
            return {'status':'answered'}
        with patch.object(engine,'_chat',side_effect=work),patch('localmm_rag.engine.write_json',side_effect=OSError('write failed')),cancellation_scope(token):
            with self.assertRaises(OSError):engine.chat('question')
        self.assertEqual(token.audits[0]['text'],'preserve')

    def test_active_request_never_expires_and_capacity_is_bounded(self):
        now=[0.0];registry=CancelRegistry(capacity=1,ttl=600,clock=lambda:now[0])
        token=registry.start(CONTROL);now[0]=601
        other={'request_id':'d'*32,'cancel_token':'e'*64}
        with self.assertRaises(OverflowError):registry.start(other)
        registry.finish(token);now[0]=1202
        self.assertIsNotNone(registry.start(other))

    def test_cancelled_is_not_an_ordinary_retryable_exception(self):
        self.assertFalse(issubclass(RequestCancelled,Exception))

    def test_engine_cancellation_persists_trace_without_degraded_answer_or_secret(self):
        from localmm_rag.engine import RagEngine
        registry=CancelRegistry();token=registry.start(CONTROL)
        engine=RagEngine.__new__(RagEngine);engine.runtime_identity={};engine.trace_dir=Path('unused')
        def work(query,record):
            record['evidence']=[{'id':'E1'}]
            registry.cancel(CONTROL)
            remaining_timeout()
        engine._degraded_delivery=Mock()
        with patch.object(engine,'_chat',side_effect=work),patch('localmm_rag.engine.write_json') as saved:
            with self.assertRaises(RequestCancelled),cancellation_scope(token):engine.chat('question')
        engine._degraded_delivery.assert_not_called()
        record=saved.call_args.args[1]
        self.assertEqual(record['status'],'cancelled')
        self.assertEqual(record['request_control_id'],CONTROL['request_id'])
        self.assertNotIn(CONTROL['cancel_token'],json.dumps(record))

    def test_isolated_ingestion_builder_keeps_package_context_and_cancel_token(self):
        from localmm_rag import ingestion,indexing
        builder=ingestion._load_file(Path(indexing.__file__),ingestion.__package__+'.ingestion_indexing')
        self.assertIsNot(builder,indexing)
        self.assertIs(builder.checkpoint,checkpoint)
        registry=CancelRegistry();token=registry.start(CONTROL);registry.cancel(CONTROL)
        with self.assertRaises(RequestCancelled),cancellation_scope(token):builder.remaining_timeout()

    def test_completed_http_payload_survives_cancellation_before_return_to_auditor(self):
        from localmm_rag.indexing import api_json
        registry=CancelRegistry();token=registry.start(CONTROL)
        original={'embeddings':[[0.25,-0.5]],'done':True}
        response=Mock();response.__enter__=Mock(return_value=BytesIO(json.dumps(original).encode()))
        response.__exit__=Mock(side_effect=lambda *args:registry.cancel(CONTROL))
        def completed(*args):
            registry.cancel(CONTROL)
            return original
        with patch('localmm_rag.indexing.loopback_json',side_effect=completed),cancellation_scope(token):
            with self.assertRaises(RequestCancelled) as raised:api_json('http://127.0.0.1:1/api/embed',{'input':['query']})
        self.assertEqual(raised.exception.completed_http_responses[0]['response'],original)

    def test_completed_generation_survives_cancel_during_post_identity_check(self):
        from localmm_rag.generation import LocalGenerator
        generator=LocalGenerator.__new__(LocalGenerator)
        generator.model='synthetic';generator.api='http://127.0.0.1:1';generator.identity={'digest':'d'}
        generator.verify_identity=Mock(side_effect=[None,RequestCancelled('after generation')])
        response={'done':True,'done_reason':'stop','message':{'content':'original answer'}}
        with patch('localmm_rag.generation.api_json',return_value=response):
            with self.assertRaises(RequestCancelled) as raised:generator.generate('system','user')
        self.assertEqual(raised.exception.generation_trace['response'],response)

    def test_atomic_completion_wins_over_late_cancel_but_not_pending_cancel(self):
        registry=CancelRegistry();token=registry.start(CONTROL);registry.complete(token)
        self.assertEqual(registry.cancel(CONTROL),'completed')
        registry.finish(token)
        self.assertEqual(registry.cancel(CONTROL),'completed')
        other={'request_id':'c'*32,'cancel_token':'d'*64}
        token=registry.start(other);registry.cancel(other)
        with self.assertRaises(RequestCancelled):registry.complete(token)

    def test_completed_ranking_audit_is_retained_when_later_stage_is_cancelled(self):
        from localmm_rag.cancellation import retain_completed,completed_audits
        registry=CancelRegistry();token=registry.start(CONTROL)
        row={'stage':'rank_batch','values':[{'document_index':0,'score':0.9}]}
        with cancellation_scope(token):
            retain_completed(row)
            row['values'].clear()
            registry.cancel(CONTROL)
            with self.assertRaises(RequestCancelled) as raised:remaining_timeout()
            self.assertEqual(completed_audits()[0]['values'][0]['score'],0.9)
        self.assertEqual(raised.exception.completed_stage_audits[0]['values'][0]['score'],0.9)

    def test_real_rerank_loop_retains_completed_batch_scores_and_input_ids_on_cancel(self):
        from localmm_rag.rerank import LocalReranker
        from localmm_rag.engine import RagEngine
        registry=CancelRegistry();token=registry.start(CONTROL)
        class Tensor:
            def to(self,*args):return self
            def reshape(self,*args):return self
            def float(self):return self
            def cpu(self):return self
            def tolist(self):return [0.9]
        def model(**kwargs):
            registry.cancel(CONTROL)
            return SimpleNamespace(logits=Tensor())
        ranker=LocalReranker.__new__(LocalReranker)
        ranker.kind='bge';ranker.batch_size=1;ranker.device='synthetic';ranker.model_path=Path('synthetic-model')
        ranker.prepare=lambda q,docs:[{'input_ids':[1],'original_tokens':1,'used_tokens':1,'truncated':False} for _ in docs]
        ranker.load=lambda:None;ranker.model=model
        ranker.tokenizer=SimpleNamespace(pad=lambda *args,**kwargs:{'input_ids':Tensor()})
        engine=RagEngine.__new__(RagEngine);engine.runtime_identity={};engine.trace_dir=Path('unused')
        engine.reranker=ranker
        engine.index=SimpleNamespace(chunks={cid:{'semantic_text':cid} for cid in ('c1','c2')},
            search=lambda *args,**kwargs:{'dense':[{'chunk_id':'c1','score':1.},{'chunk_id':'c2','score':.5}],'bm25':[]})
        fake_torch=SimpleNamespace(inference_mode=nullcontext,sigmoid=lambda value:value)
        with patch.dict(sys.modules,{'torch':fake_torch}),patch.object(engine,'_chat',side_effect=lambda q,r:engine.retrieve(q)),\
                patch('localmm_rag.engine.write_json') as saved,cancellation_scope(token):
            with self.assertRaises(RequestCancelled):engine.chat('query')
        rows=saved.call_args.args[1]['completed_stage_audits']
        self.assertEqual(rows[0]['stage'],'candidate_routes')
        self.assertEqual(rows[1]['units'][0]['unit_id'],'c1')
        self.assertEqual(rows[2]['stage'],'rerank_batch')
        self.assertEqual(rows[2]['start_document_index'],0)
        self.assertEqual(rows[2]['values'][0]['score'],0.9)
        self.assertEqual(rows[2]['values'][0]['used_tokens'],1)

    def test_successfully_persisted_trace_releases_large_registry_audits(self):
        from localmm_rag.cancellation import retain_completed
        from localmm_rag.engine import RagEngine
        registry=CancelRegistry();token=registry.start(CONTROL)
        engine=RagEngine.__new__(RagEngine);engine.runtime_identity={};engine.trace_dir=Path('unused')
        def work(query,record):
            retain_completed({'stage':'source','text':'data'*5000})
            return {'status':'answered'}
        with patch.object(engine,'_chat',side_effect=work),patch('localmm_rag.engine.write_json') as saved,cancellation_scope(token):
            engine.chat('question')
        self.assertEqual(saved.call_args.args[1]['completed_stage_audits'][0]['text'],'data'*5000)
        self.assertEqual(token.audits,[])
        registry.complete(token);registry.finish(token)
        self.assertEqual(registry.cancel(CONTROL),'completed')


if __name__=='__main__':unittest.main()
