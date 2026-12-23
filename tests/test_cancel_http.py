"""Real loopback HTTP verifies cancellation and the shared GPU busy lock.

The deterministic worker is explicitly synthetic; no GPU/online inference is
required for these protocol and race tests.
"""
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
import uuid
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.cancellation import checkpoint
from localmm_rag.indexing import remaining_timeout
from localmm_rag.server import make_handler

CONTROL={'request_id':'a'*32,'cancel_token':'b'*64}


class CancelHTTPTests(unittest.TestCase):
    def setUp(self):
        self.busy=threading.Lock()
        self.started=threading.Event();self.allow_checkpoint=threading.Event()
        self.calls=[]
        self.on_return=lambda:None
        def chat(query,**options):
            self.calls.append(options)
            self.started.set()
            if query=='wait':
                if not self.allow_checkpoint.wait(4):raise RuntimeError('Synthetic worker stalled')
                # Mirrors a non-interruptible current GPU batch finishing.
                remaining_timeout()
            checkpoint()
            self.on_return()
            return {'status':'answered','answer':'synthetic result','trace_id':'synthetic-trace'}
        # Test artifacts remain private and are redirected by export verification.
        # Stay inside the checkout in both workspace and public layouts;
        # .test-artifacts is ignored and raw fixture outcomes remain available.
        base=Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS') or
            str(Path(__file__).resolve().parents[1]/'.test-artifacts'))
        self.root=base/'cancel-http'/uuid.uuid4().hex
        engine=SimpleNamespace(chat=chat,generator=SimpleNamespace(model='test',identity={'digest':'test'}),
            index=SimpleNamespace(source_sha='test'),work_root=self.root)
        handler=make_handler(engine,self.busy,SimpleNamespace(resolve=lambda value:value))
        handler.log_message=lambda *args:None
        self.http=ThreadingHTTPServer(('127.0.0.1',0),handler)
        self.http.daemon_threads=True
        self.worker=threading.Thread(target=self.http.serve_forever,daemon=True);self.worker.start()
        self.origin='http://127.0.0.1:'+str(self.http.server_port)

    def tearDown(self):
        self.allow_checkpoint.set();self.http.shutdown();self.http.server_close();self.worker.join(3)

    def request(self,path,payload=None,headers=None):
        data=None if payload is None else json.dumps(payload).encode()
        request=Request(self.origin+path,data=data,headers={'Content-Type':'application/json',**(headers or {})})
        try:
            with urlopen(request,timeout=6) as response:return response.status,json.load(response)
        except HTTPError as error:return error.code,json.load(error)

    def wait_idle(self):
        # The HTTP body may arrive before finally has persisted the outcome.
        # Wait for the actual worker-owned lock, not an arbitrary sleep.
        self.assertTrue(self.busy.acquire(timeout=3))
        self.busy.release()

    def test_cancel_before_chat_never_enters_inference_and_cannot_restart_same_id(self):
        self.assertEqual(self.request('/chat/cancel',CONTROL)[1]['status'],'cancel_requested')
        response=self.request('/chat',{'query':'normal','allow_codex':False,'request_control':CONTROL})
        self.assertEqual(response[1]['status'],'cancelled');self.assertEqual(self.calls,[])
        self.wait_idle()
        self.assertFalse(self.busy.locked())
        self.assertEqual(self.request('/chat',{'query':'normal','allow_codex':False,'request_control':CONTROL})[0],409)

    def test_unconfirmed_runtime_exit_keeps_busy_quarantine_and_explains_health(self):
        from localmm_rag.runtime_process import RuntimeExitUnconfirmed
        def uncertain():raise RuntimeExitUnconfirmed('synthetic missing receipt')
        self.on_return=uncertain
        code,result=self.request('/chat',{'query':'normal','allow_codex':False,'request_control':CONTROL})
        self.assertEqual(code,503)
        health=self.request('/health')[1]
        self.assertEqual(health['status'],'runtime_exit_unconfirmed')
        self.assertTrue(health['is_busy'])
        self.assertEqual(self.request('/chat',{'query':'normal','allow_codex':False})[0],503)

    def test_live_cancel_does_not_release_gpu_until_worker_checkpoint_and_exits_without_answer(self):
        with ThreadPoolExecutor(max_workers=1) as executor:
            response=executor.submit(self.request,'/chat',{'query':'wait','allow_codex':False,'request_control':CONTROL})
            self.assertTrue(self.started.wait(3))
            code,ack=self.request('/chat/cancel',CONTROL)
            self.assertEqual(code,200);self.assertEqual(ack['status'],'cancel_requested')
            self.assertTrue(ack['runtime_interrupt_supported'])
            self.assertEqual(ack['provider_exit_policy'],'serial_fence_or_quarantine')
            self.assertTrue(self.request('/health')[1]['is_busy'])
            self.assertEqual(self.request('/chat',{'query':'normal','allow_codex':False})[0],503)
            self.allow_checkpoint.set()
            code,result=response.result(timeout=3)
        self.assertEqual(code,200);self.assertEqual(result['status'],'cancelled')
        self.assertNotIn('synthetic result',result['answer'])
        self.assertNotIn('request_control',self.calls[0])
        self.wait_idle()
        self.assertFalse(self.busy.locked())
        self.assertEqual(self.request('/chat/cancel',CONTROL)[1]['status'],'cancelled')
        self.assertEqual(self.request('/chat',{'query':'normal','allow_codex':False})[1]['status'],'answered')

    def test_wrong_capability_origin_and_media_do_not_cancel_active_work(self):
        with ThreadPoolExecutor(max_workers=1) as executor:
            response=executor.submit(self.request,'/chat',{'query':'wait','allow_codex':False,'request_control':CONTROL})
            self.assertTrue(self.started.wait(3))
            self.assertEqual(self.request('/chat/cancel',{**CONTROL,'cancel_token':'c'*64})[0],403)
            self.assertEqual(self.request('/chat/cancel',CONTROL,{'Origin':'http://foreign'})[0],403)
            self.assertEqual(self.request('/chat/cancel',CONTROL,{'Content-Type':'text/plain'})[0],400)
            self.allow_checkpoint.set()
            self.assertEqual(response.result(timeout=3)[1]['status'],'answered')

    def test_invalid_chat_control_fails_before_inference(self):
        code,_=self.request('/chat',{'query':'normal','allow_codex':False,'request_control':{'request_id':'../file'}})
        self.assertEqual(code,400);self.assertEqual(self.calls,[])

    def test_pre_engine_cancel_is_durably_recorded_without_capability_secret(self):
        self.request('/chat/cancel',CONTROL)
        self.request('/chat',{'query':'normal','allow_codex':False,'request_control':CONTROL})
        self.wait_idle()
        records=list((self.root/'workspace/data/rag/cancellation_outcomes').glob('*.json'))
        self.assertEqual(len(records),1)
        saved=json.loads(records[0].read_text(encoding='utf-8'))
        self.assertEqual(saved['status'],'cancelled')
        self.assertEqual(saved['request_id'],CONTROL['request_id'])
        self.assertNotIn(CONTROL['cancel_token'],json.dumps(saved))

    def test_cancel_after_engine_returns_keeps_trace_link_and_blocks_answer_delivery(self):
        self.on_return=lambda:self.request('/chat/cancel',CONTROL)
        _,result=self.request('/chat',{'query':'normal','allow_codex':False,'request_control':CONTROL})
        self.assertEqual(result['status'],'cancelled')
        self.assertEqual(result['trace_id'],'synthetic-trace')
        self.wait_idle()
        records=list((self.root/'workspace/data/rag/cancellation_outcomes').glob('*.json'))
        saved=json.loads(records[0].read_text(encoding='utf-8'))
        self.assertEqual(saved['engine_trace_id'],'synthetic-trace')
        self.assertEqual(saved['status'],'cancelled')


if __name__=='__main__':unittest.main()
