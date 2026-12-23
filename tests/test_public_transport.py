import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from localmm_rag.codex_fallback import CodexFallback,codex_command

class PublicTransportTests(unittest.TestCase):
    def test_reference_protocol_is_explicit_and_keeps_legacy_default(self):
        with tempfile.TemporaryDirectory() as directory:
            legacy=CodexFallback(Path(directory));self.assertFalse(legacy.public_reference_binding)
        with tempfile.TemporaryDirectory() as directory:
            runner=CodexFallback(Path(directory),public_reference_binding=True);job=runner.jobs/'refs';job.mkdir()
            url='https://www.weather.gov/source'
            item={'type':'web_search','action':{'type':'open_page','url':url},'results':[
              {'type':'text_result','url':url,'title':'Actual title','ref_id':'turn1view0','snippet':'Total lines: 10'}]}
            (job/'events.jsonl').write_text(json.dumps({'type':'item.completed','item':item})+'\n'+json.dumps({'type':'turn.completed'}))
            answer={'status':'answered','claims':[{'text':'事实','source_ids':['W1']}],
              'sources':[{'id':'W1','ref_id':'turn1view0'}],'images':[]}
            with patch.object(runner,'generate',return_value={'job_id':'refs','content':json.dumps(answer)}) as generated:
                trace=runner.generate_public('自然问题')
            self.assertEqual(trace['public_source_binding'],'provider_ref_v1')
            self.assertEqual(trace['public_answer']['sources'][0]['url'],url)
            self.assertIn('ref_id',generated.call_args.args[0])
            self.assertEqual(set(generated.call_args.args[2]['properties']['sources']['items']['properties']),{'id','ref_id'})
            self.assertEqual(json.loads(generated.call_args.args[1]),{'question':'自然问题','original_question':'自然问题'})

    def test_reference_protocol_flag_requires_an_actual_boolean(self):
        with tempfile.TemporaryDirectory() as directory:
            for bad in ('yes',1,None):
                with self.subTest(bad=bad),self.assertRaises(ValueError):CodexFallback(Path(directory),public_reference_binding=bad)

    def test_public_command_explicit_search_and_restricted_tools(self):
        command=codex_command('/job','/schema','/answer',[],public_lookup=True)
        self.assertIn('web_search="live"',command)
        for feature in ('shell_tool','unified_exec','apps','browser_use','computer_use','multi_agent'):
            self.assertIn('features.'+feature+'=false',command)
        # Native web_search itself needs the configured Code Mode host. Turning
        # it off removes the permitted tool too, not just local code execution.
        self.assertNotIn('features.code_mode_host=false',command)
        legacy=codex_command('/job','/schema','/answer',[])
        self.assertNotIn('web_search="live"',legacy)
        self.assertFalse(any('features.' in value for value in legacy))

    def test_public_method_uses_only_question_and_actual_web_receipts(self):
        with tempfile.TemporaryDirectory() as directory:
            runner=CodexFallback(Path(directory));job=runner.jobs/'test';job.mkdir()
            url='https://www.weather.gov/jetstream/radar'
            events=[{'type':'item.completed','item':{'type':'web_search','action':{'type':'open_page','url':url},
              'results':[{'type':'text_result','title':'Radar','url':url,'ref_id':'turn1view0','snippet':'Total lines: 10'}]}},{'type':'turn.completed'}]
            (job/'events.jsonl').write_text('\n'.join(json.dumps(e) for e in events))
            raw={'status':'answered','claims':[{'text':'简短解释','source_ids':['W1']}],
              'sources':[{'id':'W1','title':'Radar','url':url}],'images':[]}
            with patch.object(runner,'generate',return_value={'job_id':'test','content':json.dumps(raw)}) as generated:
                result=runner.generate_public('独立问题',original_question='原题')
            self.assertEqual(json.loads(generated.call_args.args[1]),{'question':'独立问题','original_question':'原题'})
            self.assertTrue(generated.call_args.kwargs['_public_lookup'])
            self.assertEqual(result['public_answer']['source_origin'],'public_web')
            self.assertTrue(result['public_answer']['sources'][0]['page_open_observed'])
            self.assertTrue((job/'public_validation.json').is_file())

    def test_public_prompt_does_not_reuse_fixed_book_search_prohibition(self):
        with tempfile.TemporaryDirectory() as directory:
            runner=CodexFallback(Path(directory))
            def transport(command,**options):
                job=next(runner.jobs.iterdir());(job/'answer.json').write_text('{}')
                return SimpleNamespace(returncode=0)
            with patch('localmm_rag.codex_fallback.codex_command',return_value=['fake']),patch('localmm_rag.codex_fallback.subprocess.run',side_effect=transport):
                runner.generate('公开系统','题目',{'type':'object'},_public_lookup=True)
            prompt=(next(runner.jobs.iterdir())/'prompt.txt').read_text(encoding='utf-8')
            self.assertNotIn('不调用命令或搜索工具',prompt)
            self.assertIn('web_search',prompt)

    def test_actual_control_error_is_tool_failure_not_missing_knowledge(self):
        with tempfile.TemporaryDirectory() as directory:
            runner=CodexFallback(Path(directory));job=runner.jobs/'failed';job.mkdir()
            (job/'events.jsonl').write_text(json.dumps({'type':'item.completed','item':{'type':'error','message':'Code Mode is unavailable because code-mode host is disabled'}})+'\n'+json.dumps({'type':'turn.completed'}))
            raw={'status':'insufficient','claims':[{'text':'工具不可用','source_ids':[]}],'sources':[],'images':[]}
            with patch.object(runner,'generate',return_value={'job_id':'failed','content':json.dumps(raw)}):
                with self.assertRaises(ValueError) as caught:runner.generate_public('问题')
            self.assertEqual(caught.exception.codex_trace.get('failure_kind'),'tool_unavailable')

    def test_real_generate_stack_preserves_transport_and_public_manifests(self):
        with tempfile.TemporaryDirectory() as directory:
            runner=CodexFallback(Path(directory));url='https://www.weather.gov/a'
            raw={'status':'answered','claims':[{'text':'事实','source_ids':['W1']}],
              'sources':[{'id':'W1','title':'Source','url':url}],'images':[]}
            events=[{'type':'item.completed','item':{'type':'web_search','action':{'type':'open_page','url':url},
              'results':[{'type':'text_result','title':'Source','url':url,'ref_id':'turn1view0','snippet':'Total lines: 10'}]}},{'type':'turn.completed','usage':{}}]
            def transport(command,**options):
                job=next(runner.jobs.iterdir());(job/'answer.json').write_text(json.dumps(raw))
                options['stdout'].write(('\n'.join(json.dumps(e) for e in events)+'\n').encode())
                return SimpleNamespace(returncode=0)
            with patch('localmm_rag.codex_fallback.codex_command',return_value=['fake']),patch('localmm_rag.codex_fallback.subprocess.run',side_effect=transport):
                result=runner.generate_public('问题')
            job=next(runner.jobs.iterdir())
            self.assertTrue((job/'manifest.json').is_file());self.assertTrue((job/'public_manifest.json').is_file())
            self.assertNotIn('public_answer',json.loads((job/'manifest.json').read_text()))
            self.assertEqual(result['public_answer']['status'],'answered')
