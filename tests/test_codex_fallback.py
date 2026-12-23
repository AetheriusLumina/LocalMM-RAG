"""Codex fallback must attach source pages and keep model execution read-only."""
from pathlib import Path
import os
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.codex_fallback import wsl_path, codex_command, CodexFallback
from unittest.mock import patch
import tempfile
import subprocess
import json
import hashlib


def temporary_job_root():
    """Keep synthetic job files outside an exported read-only source tree."""
    base=Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS') or
        Path(__file__).resolve().parents[1]/'.test-artifacts/codex-fallback')
    base.mkdir(parents=True,exist_ok=True)
    return base


class CodexFallbackTests(unittest.TestCase):
    def test_known_terminal_quota_is_not_lost_if_wrapper_later_times_out(self):
        with tempfile.TemporaryDirectory(dir=temporary_job_root()) as directory:
            fallback=CodexFallback(Path(directory))
            def expired(command,**kwargs):
                kwargs['stdout'].write(b'{"type":"turn.failed","error":{"message":"You have hit your usage limit."}}\n')
                kwargs['stdout'].flush()
                raise subprocess.TimeoutExpired(command,150)
            with patch('localmm_rag.codex_fallback.subprocess.run',side_effect=expired):
                with self.assertRaises(subprocess.TimeoutExpired) as caught:fallback.generate('规则','问题',{'type':'object'})
            self.assertEqual(caught.exception.codex_trace.get('failure_kind'),'usage_limit')
            self.assertTrue(caught.exception.codex_trace['timed_out'])

    def test_provider_usage_failure_is_classified_without_exposing_or_losing_events(self):
        with tempfile.TemporaryDirectory(dir=temporary_job_root()) as directory:
            fallback=CodexFallback(Path(directory))
            event={'type':'turn.failed','error':{'message':'You have hit your usage limit. private-account-detail'}}
            command=[sys.executable,'-X','utf8','-c','import sys; print(sys.argv[1]); sys.exit(1)',json.dumps(event)]
            with patch('localmm_rag.codex_fallback.codex_command',return_value=command):
                with self.assertRaises(RuntimeError) as caught:fallback.generate('规则','问题',{'type':'object'})
            trace=caught.exception.codex_trace
            self.assertEqual(trace.get('failure_kind'),'usage_limit')
            self.assertNotIn('private-account-detail',str(caught.exception))
            job=next(fallback.jobs.iterdir())
            self.assertIn('private-account-detail',(job/'events.jsonl').read_text(encoding='utf-8'))
            self.assertIsNone(trace['usage'])

    def test_model_text_cannot_report_a_provider_quota_failure_and_timeout_is_distinct(self):
        cases=[(1,{'type':'item.completed','item':{'type':'agent_message','text':'You have hit your usage limit.'}},'unknown'),
               (124,{'type':'turn.started'},'timeout')]
        for code,event,kind in cases:
            with self.subTest(kind=kind),tempfile.TemporaryDirectory(dir=temporary_job_root()) as directory:
                fallback=CodexFallback(Path(directory))
                command=[sys.executable,'-X','utf8','-c','import sys; print(sys.argv[1]); sys.exit(int(sys.argv[2]))',json.dumps(event),str(code)]
                with patch('localmm_rag.codex_fallback.codex_command',return_value=command):
                    with self.assertRaises(RuntimeError) as caught:fallback.generate('规则','问题',{'type':'object'})
                self.assertEqual(caught.exception.codex_trace.get('failure_kind'),kind)

    def test_compact_runner_archives_original_and_keeps_attached_image_bytes(self):
        with tempfile.TemporaryDirectory(dir=temporary_job_root()) as directory:
            root=Path(directory);image=root/'source.png';image.write_bytes(b'preserved synthetic image bytes')
            digest=hashlib.sha256(image.read_bytes()).hexdigest()
            source=json.dumps({'evidence':[{'text':r'$\omega=Dp/Dt$'}],
                'navigation':{'candidates':[{'id':f'P{i}','pdf_page':i,'preview':'原文'*40} for i in range(20)]}},ensure_ascii=False)
            fallback=CodexFallback(root,compact_navigation=True)
            def command(job,schema,output,images,timeout,*,cli_path):
                from localmm_rag.codex_fallback import wsl_path
                self.assertEqual(cli_path,wsl_path((fallback.root/"codex-linux/bin/codex").resolve()))
                target=fallback.jobs/job.split('/')[-1]/'answer.json'
                script="import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('{\"ok\":true}',encoding='utf-8'); print('{\"type\":\"turn.completed\",\"usage\":{\"input_tokens\":100}}')"
                return [sys.executable,'-X','utf8','-c',script,str(target)]
            with patch('localmm_rag.codex_fallback.codex_command',side_effect=command):
                trace=fallback.generate('规则',source,{'type':'object'},[{'path':str(image),'sha256':digest}])
            job=next(fallback.jobs.iterdir())
            self.assertEqual((job/'source_input.txt').read_text(encoding='utf-8'),source)
            self.assertEqual((job/'page_1.png').read_bytes(),image.read_bytes())
            self.assertEqual(trace['images'],[{'sha256':digest}])
            self.assertEqual(trace['input_encoding']['encoding'],'navigation-rows-v1')
            self.assertIn('candidate_columns',(job/'prompt.txt').read_text(encoding='utf-8'))

    def test_missing_damaged_or_ambiguous_usage_is_unknown_not_zero(self):
        cases=['', 'not-json', '{"type":"turn.completed"}',
            '{"type":"turn.completed","usage":{"input_tokens":1}}\n{"type":"turn.completed","usage":{"input_tokens":2}}']
        for events in cases:
            with self.subTest(events=events),tempfile.TemporaryDirectory(dir=temporary_job_root()) as directory:
                fallback=CodexFallback(Path(directory))
                def command(job,schema,output,images,timeout,*,cli_path):
                    from localmm_rag.codex_fallback import wsl_path
                    self.assertEqual(cli_path,wsl_path((fallback.root/"codex-linux/bin/codex").resolve()))
                    target=fallback.jobs/job.split('/')[-1]/'answer.json'
                    script="import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('{\"ok\":true}',encoding='utf-8'); print(sys.argv[2])"
                    return [sys.executable,'-X','utf8','-c',script,str(target),events]
                with patch('localmm_rag.codex_fallback.codex_command',side_effect=command):
                    trace=fallback.generate('规则','问题',{'type':'object'})
                self.assertIsNone(trace['usage']);self.assertEqual(trace['usage_source'],'unavailable')

    def test_real_terminal_usage_is_retained_without_double_counting_reasoning(self):
        with tempfile.TemporaryDirectory(dir=temporary_job_root()) as directory:
            fallback=CodexFallback(Path(directory))
            def command(job,schema,output,images,timeout,*,cli_path):
                from localmm_rag.codex_fallback import wsl_path
                self.assertEqual(cli_path,wsl_path((fallback.root/"codex-linux/bin/codex").resolve()))
                target=fallback.jobs/job.split('/')[-1]/'answer.json'
                event={'type':'turn.completed','usage':{'input_tokens':123,'output_tokens':40,'reasoning_output_tokens':12}}
                script="import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('{\"ok\":true}',encoding='utf-8'); print(sys.argv[2])"
                return [sys.executable,'-X','utf8','-c',script,str(target),json.dumps(event)]
            with patch('localmm_rag.codex_fallback.codex_command',side_effect=command):
                result=fallback.generate('规则','问题',{'type':'object'})
            self.assertEqual(result.get('usage'),{'input_tokens':123,'output_tokens':40,'reasoning_output_tokens':12})
            self.assertEqual(result['usage_source'],'terminal_turn_completed')

    def test_windows_path_is_converted_without_shell_interpolation(self):
        self.assertEqual(wsl_path(r'D:\Example\Data\a b.png'),'/mnt/d/Example/Data/a b.png')
        with self.assertRaises(ValueError):wsl_path(r'\\server\private')

    def test_image_attachments_schema_and_sandbox_are_explicit(self):
        command=codex_command('/mnt/d/job','/mnt/d/schema.json','/mnt/d/result.json',['/mnt/d/page81.png','/mnt/d/page82.png'])
        self.assertIn('read-only',command)
        self.assertEqual(command.count('--image'),2)
        self.assertIn('--output-schema',command)
        self.assertIn('--ephemeral',command)
        self.assertNotIn('--dangerously-bypass-approvals-and-sandbox',command)
        self.assertEqual(command[-1],'-')

    def test_timed_out_codex_keeps_partial_events_and_error_output(self):
        with tempfile.TemporaryDirectory(dir=temporary_job_root()) as directory:
            fallback=CodexFallback(Path(directory))
            expired=subprocess.TimeoutExpired(['wsl.exe'],150,output=b'partial event\n',stderr=b'partial error\n')
            with patch('localmm_rag.codex_fallback.subprocess.run',side_effect=expired):
                with self.assertRaises(subprocess.TimeoutExpired):fallback.generate('规则','问题',{'type':'object'})
            job=next(fallback.jobs.iterdir())
            self.assertTrue((job/'events.jsonl').exists())
            self.assertEqual((job/'events.jsonl').read_text(encoding='utf-8'),'partial event\n')
            self.assertEqual((job/'stderr.log').read_text(encoding='utf-8'),'partial error\n')
            self.assertIsNone(expired.codex_trace['usage'])

    def test_linux_process_group_is_supervised_before_windows_wait_expires(self):
        command=codex_command('/mnt/d/job','/mnt/d/schema','/mnt/d/answer',[])
        self.assertIn('/usr/bin/timeout',command)
        self.assertIn('--kill-after=1s',command)

    def test_nearly_exhausted_budget_cannot_disable_linux_timeout(self):
        with self.assertRaises(TimeoutError):codex_command('/mnt/d/job','/mnt/d/schema','/mnt/d/answer',[],timeout=3.0001)

    def test_interruption_keeps_events_streamed_before_process_completion(self):
        with tempfile.TemporaryDirectory(dir=temporary_job_root()) as directory:
            fallback=CodexFallback(Path(directory))
            def interrupted(command,**kwargs):
                if kwargs.get('stdout') is not None:
                    kwargs['stdout'].write(b'event before interruption\n');kwargs['stdout'].flush()
                raise KeyboardInterrupt()
            with patch('localmm_rag.codex_fallback.subprocess.run',side_effect=interrupted):
                with self.assertRaises(KeyboardInterrupt):fallback.generate('规则','问题',{'type':'object'})
            job=next(fallback.jobs.iterdir())
            self.assertTrue((job/'events.jsonl').exists())
            self.assertEqual((job/'events.jsonl').read_text(encoding='utf-8'),'event before interruption\n')

    def test_real_local_subprocess_streams_logs_and_returns_complete_output(self):
        # Real OS redirection, with only the external Codex command substituted.
        with tempfile.TemporaryDirectory(dir=temporary_job_root()) as directory:
            fallback=CodexFallback(Path(directory))
            def command(job,schema,output,images,timeout,*,cli_path):
                from localmm_rag.codex_fallback import wsl_path
                self.assertEqual(cli_path,wsl_path((fallback.root/"codex-linux/bin/codex").resolve()))
                target=fallback.jobs/job.split('/')[-1]/'answer.json'
                script="import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('{\"ok\":true}',encoding='utf-8'); print('complete event'); print('diagnostic',file=sys.stderr)"
                return [sys.executable,'-X','utf8','-c',script,str(target)]
            with patch('localmm_rag.codex_fallback.codex_command',side_effect=command):
                result=fallback.generate('规则','问题',{'type':'object'})
            self.assertEqual(json.loads(result['content']),{'ok':True})
            job=next(fallback.jobs.iterdir())
            self.assertEqual((job/'events.jsonl').read_text(encoding='utf-8').strip(),'complete event')
            self.assertEqual((job/'stderr.log').read_text(encoding='utf-8').strip(),'diagnostic')
