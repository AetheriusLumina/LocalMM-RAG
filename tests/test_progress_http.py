"""Real loopback progress reads must not wait on the inference busy lock."""
from concurrent.futures import ThreadPoolExecutor
import threading
import unittest
import test_cancel_http as fixture_http
from localmm_rag.cancellation import report_progress
CONTROL=fixture_http.CONTROL

class ProgressHTTPTests(unittest.TestCase):
    setUp=fixture_http.CancelHTTPTests.setUp
    tearDown=fixture_http.CancelHTTPTests.tearDown
    request=fixture_http.CancelHTTPTests.request
    wait_idle=fixture_http.CancelHTTPTests.wait_idle
    def test_progress_reads_during_work_and_hides_previews_after_completion(self):
        published=threading.Event();release=threading.Event()
        def midway():
            report_progress('online_review',{'kind':'unverified_local_draft','text':'待核验本地草稿'})
            published.set();release.wait(3)
        self.on_return=midway
        with ThreadPoolExecutor(max_workers=1) as executor:
            answer=executor.submit(self.request,'/chat',{'query':'wait','allow_codex':False,'request_control':CONTROL})
            self.assertTrue(self.started.wait(2));self.allow_checkpoint.set();self.assertTrue(published.wait(2))
            try:
                code,progress=self.request('/chat/progress',CONTROL)
                self.assertEqual(code,200);self.assertEqual(progress['stage'],'online_review')
                self.assertIn('待核验',progress['partial_draft']['text']);self.assertTrue(self.busy.locked())
                self.assertEqual(self.request('/chat/progress',{**CONTROL,'cancel_token':'c'*64})[0],403)
                self.assertEqual(self.request('/chat/progress',CONTROL,{'Origin':'http://foreign.invalid'})[0],403)
                self.assertEqual(self.request('/chat/progress',{**CONTROL,'question':'private'})[0],400)
            finally:release.set()
            self.assertEqual(answer.result()[0],200)
        self.wait_idle();done=self.request('/chat/progress',CONTROL)[1]
        self.assertEqual(done['state'],'completed');self.assertIsNone(done['partial_draft'])

    def test_unknown_progress_does_not_start_model_or_cancel_tombstone(self):
        self.assertEqual(self.request('/chat/progress',CONTROL)[1]['state'],'waiting')
        self.assertEqual(self.calls,[])
        self.assertEqual(self.request('/chat',{'query':'normal','allow_codex':False,'request_control':CONTROL})[1]['status'],'answered')
