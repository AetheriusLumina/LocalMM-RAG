import json
import threading
import unittest
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from localmm_rag.cancellation import CancelRegistry,cancellation_scope,report_progress
from localmm_rag.request_progress import RequestProgress,local_draft_preview

CONTROL={'request_id':'a'*32,'cancel_token':'b'*64}

class RequestProgressTests(unittest.TestCase):
    def test_native_call_reports_public_or_review_stage_for_every_reader_route(self):
        from localmm_rag.codex_fallback import CodexFallback
        for public in (False,True):
            with tempfile.TemporaryDirectory() as folder:
                runner=CodexFallback(Path(folder))
                def transport(*args,**kwargs):
                    job=next(runner.jobs.iterdir());(job/'answer.json').write_text('{}')
                    return SimpleNamespace(returncode=0)
                with patch('localmm_rag.codex_fallback.codex_command',return_value=['fake']),patch('localmm_rag.codex_fallback.subprocess.run',side_effect=transport),patch('localmm_rag.codex_fallback.report_progress') as progress:
                    runner.generate('system','question',{'type':'object'},_public_lookup=public)
                progress.assert_called_with('public_lookup' if public else 'online_review')

    def test_unknown_poll_does_not_allocate_or_expose_a_request(self):
        registry=CancelRegistry(capacity=1)
        result=registry.read_progress(CONTROL)
        self.assertEqual(result['state'],'waiting');self.assertEqual(len(registry._entries),0)
        self.assertEqual(set(result),{'state','revision','stage','elapsed_seconds','partial_draft'})

    def test_progress_is_request_scoped_and_wrong_secret_cannot_read(self):
        registry=CancelRegistry();token=registry.start(CONTROL)
        with cancellation_scope(token):report_progress('retrieving')
        self.assertEqual(registry.read_progress(CONTROL)['stage'],'retrieving')
        with self.assertRaises(PermissionError):registry.read_progress({**CONTROL,'cancel_token':'c'*64})
        self.assertEqual(registry.read_progress({**CONTROL,'request_id':'d'*32})['state'],'waiting')

    def test_cancel_and_completion_hide_and_close_old_previews(self):
        for cancel in (False,True):
            registry=CancelRegistry();token=registry.start(CONTROL)
            with cancellation_scope(token):report_progress('online_review',{'kind':'unverified_local_draft','text':'待核验文字'})
            self.assertIsNotNone(registry.read_progress(CONTROL)['partial_draft'])
            if cancel:registry.cancel(CONTROL)
            else:registry.complete(token)
            with cancellation_scope(token):report_progress('local_answer',{'kind':'unverified_local_draft','text':'旧结果'})
            result=registry.read_progress(CONTROL)
            self.assertIsNone(result['partial_draft'])
            self.assertEqual(result['state'],'cancel_requested' if cancel else 'completed')

    def test_active_requests_do_not_expire_but_read_does_not_extend_terminal_ttl(self):
        now=[0.0];registry=CancelRegistry(clock=lambda:now[0]);token=registry.start(CONTROL)
        now[0]=700;self.assertEqual(registry.read_progress(CONTROL)['state'],'running')
        registry.complete(token);now[0]=1200
        self.assertEqual(registry.read_progress(CONTROL)['state'],'completed')
        now[0]=1301;self.assertEqual(registry.read_progress(CONTROL)['state'],'waiting')

    def test_producer_whitelist_budget_and_optional_reporting(self):
        progress=RequestProgress()
        self.assertFalse(progress.update('PRIVATE_UNKNOWN'))
        self.assertFalse(progress.update('local_answer',{'kind':'unverified_local_draft','text':'a'*16001}))
        self.assertFalse(progress.update('local_answer',{'kind':'unverified_local_draft','text':'ok','private':'bad'}))
        self.assertFalse(report_progress('retrieving'))
        self.assertTrue(progress.update('local_answer'))

    def test_snapshot_does_not_return_mutable_internal_state(self):
        registry=CancelRegistry();token=registry.start(CONTROL)
        with cancellation_scope(token):report_progress('online_review',{'kind':'unverified_local_draft','text':'original'})
        snapshot=registry.read_progress(CONTROL);snapshot['partial_draft']['text']='changed'
        self.assertEqual(registry.read_progress(CONTROL)['partial_draft']['text'],'original')

    def test_polling_is_independent_of_busy_model_work(self):
        registry=CancelRegistry();token=registry.start(CONTROL);done=[]
        with cancellation_scope(token):report_progress('local_answer')
        worker=threading.Thread(target=lambda:done.append(registry.read_progress(CONTROL)))
        worker.start();worker.join(timeout=1)
        self.assertFalse(worker.is_alive());self.assertEqual(done[0]['stage'],'local_answer')

    def test_preview_needs_partial_cited_text_and_real_source_links(self):
        answer={'status':'partial','answer':'解释 [E1]','evidence_ids':['E1']};evidence=[{'id':'E1'}]
        result=local_draft_preview(answer,evidence,lambda item:'- [E1] [原页](http://127.0.0.1/source.pdf#page=1)')
        self.assertIn('待核验',result['text']);self.assertIn('source.pdf#page=1',result['text'])
        for bad in ({**answer,'status':'answered'},{**answer,'evidence_ids':[]},{**answer,'evidence_ids':['E9']}):
            self.assertIsNone(local_draft_preview(bad,evidence,lambda item:'source'))
        def changed(item):raise ValueError('source changed')
        self.assertIsNone(local_draft_preview(answer,evidence,changed))

if __name__=='__main__':unittest.main()
