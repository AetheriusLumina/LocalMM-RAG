"""Supervisor expiry cannot discard a verified complete final model response."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.codex_fallback import CodexFallback


class CodexCompletionTests(unittest.TestCase):
    def invoke(self,events,answer='{"status":"insufficient","answer":"没有证据"}',returncode=124):
        # Exported source trees can be read-only. Generated jobs belong in the
        # caller's isolated test-output directory, not beside installed tests.
        base=Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS') or
            Path(__file__).resolve().parents[1]/'.test-artifacts/codex-completion')
        base.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base) as directory:
            fallback=CodexFallback(Path(directory))
            def command(job,schema,output,images,**kwargs):
                target=fallback.jobs/job.split('/')[-1]/'answer.json'
                # Real OS streams/files and exit code; no mocked success result.
                script='import pathlib,sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[2],encoding="utf-8"); print(sys.argv[3]); sys.exit(int(sys.argv[4]))'
                return [sys.executable,'-X','utf8','-c',script,str(target),answer,
                        '\n'.join(json.dumps(e,ensure_ascii=False) for e in events),str(returncode)]
            with patch('localmm_rag.codex_fallback.codex_command',side_effect=command):
                return fallback.generate('规则','问题',{'type':'object'})

    def complete_events(self,text='{"status":"insufficient","answer":"没有证据"}'):
        return [{'type':'turn.started'}, {'type':'item.completed','item':{'id':'item_0','type':'agent_message','text':text}},
                {'type':'turn.completed','usage':{'input_tokens':10,'output_tokens':5}}]

    def test_matching_final_message_and_terminal_completion_survive_supervisor_expiry(self):
        trace=self.invoke(self.complete_events())
        self.assertEqual(trace['returncode'],124)
        self.assertTrue(trace['transport_timeout_recovered'])
        self.assertEqual(json.loads(trace['content'])['answer'],'没有证据')

    def test_file_without_terminal_completion_is_not_an_answer(self):
        with self.assertRaises(RuntimeError):self.invoke(self.complete_events()[:-1])

    def test_different_file_cannot_borrow_another_event_completion(self):
        with self.assertRaises(RuntimeError):self.invoke(self.complete_events(),answer='{"answer":"different"}')

    def test_model_failure_after_completion_is_not_recovered(self):
        with self.assertRaises(RuntimeError):self.invoke(self.complete_events()+[{'type':'turn.failed','error':{'message':'failed'}}])

    def test_other_exit_failures_do_not_become_success(self):
        with self.assertRaises(RuntimeError):self.invoke(self.complete_events(),returncode=1)


if __name__=='__main__':unittest.main()
