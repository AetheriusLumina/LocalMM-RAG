"""Catalog optimizations must retain input bytes and safely use the old path."""
from datetime import datetime,timedelta,timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
try:
    from localmm_rag import catalog_snapshot as policy
except ImportError:
    policy=None

class CatalogSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(policy,'Version-bound per-job catalog guard is missing')
        base=Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS') or Path(__file__).resolve().parents[1]/'.test-artifacts/catalog-snapshot')
        base.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=base);self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.now=datetime.now(timezone.utc)
        self.cli=self.root/'codex-linux/bin/codex';self.cli.parent.mkdir(parents=True);self.cli.write_bytes(b'fixed-cli-v1')
        self.models=[{'slug':'gpt-6.1-sol','supported_reasoning_levels':[{'effort':'medium'}],
                      'opaque_future_field':{'text':'keep every model metadata field'}},
                     {'slug':'other-model','supported_reasoning_levels':[{'effort':'low'}]}]
        self.cache=self.root/'models_cache.json'
        self.raw={'client_version':'0.160.1','fetched_at':self.now.isoformat(),'identity':{'private':'never-copy'},'models':self.models}
        self.cache.write_text(json.dumps(self.raw),encoding='utf-8')
        self.bundle=policy.create_catalog_bundle(self.cache,self.cli,'0.160.1',self.root/'bundle')
        self.job=self.root/'job';self.job.mkdir()
        self.choice={'model':'gpt-6.1-sol','reasoning_effort':'medium'}
    def snapshot(self):return policy.snapshot_catalog(self.bundle,self.cli,self.job,self.choice,now=self.now)
    def alter(self,key,value):
        raw=json.loads(self.bundle.read_text(encoding='utf-8'));raw[key]=value;self.bundle.write_text(json.dumps(raw),encoding='utf-8')
    def test_full_models_array_retained_and_identity_omitted(self):
        before=self.cache.read_bytes();target,audit=self.snapshot()
        self.assertEqual(json.loads(target.read_text(encoding='utf-8')),{'models':self.models})
        self.assertNotIn('private',target.read_text(encoding='utf-8'))
        self.assertEqual(self.cache.read_bytes(),before);self.assertTrue(audit['applied'])
        self.assertEqual(audit['catalog_sha256'],hashlib.sha256(target.read_bytes()).hexdigest())
    def test_binary_changed_uses_original_path(self):
        self.cli.write_bytes(b'new-version');target,audit=self.snapshot()
        self.assertIsNone(target);self.assertEqual(audit['reason'],'cli_changed')
    def test_stale_future_and_naive_source_time_are_not_used(self):
        for value in ((self.now-timedelta(hours=49)).isoformat(),(self.now+timedelta(minutes=6)).isoformat(),self.now.replace(tzinfo=None).isoformat()):
            with self.subTest(value=value):
                self.alter('fetched_at',value);target,audit=self.snapshot();self.assertIsNone(target)
    def test_missing_model_or_effort_uses_original_path(self):
        for choice in ({'model':'missing','reasoning_effort':'medium'},{'model':'gpt-6.1-sol','reasoning_effort':'ultra'}):
            with self.subTest(choice=choice):
                self.choice=choice;target,audit=self.snapshot();self.assertIsNone(target);self.assertEqual(audit['reason'],'choice_unavailable')
    def test_damaged_catalog_hash_does_not_apply(self):
        (self.bundle.parent/'catalog.json').write_text('{}',encoding='utf-8')
        target,audit=self.snapshot();self.assertIsNone(target);self.assertEqual(audit['reason'],'catalog_changed')
    def test_traversal_or_unknown_bundle_schema_is_rejected(self):
        for key,value in [('catalog_file','../models_cache.json'),('schema','unknown')]:
            with self.subTest(key=key):
                self.alter(key,value);target,audit=self.snapshot();self.assertIsNone(target)
    def test_existing_job_catalog_is_never_overwritten(self):
        path=self.job/'model_catalog.json';path.write_bytes(b'existing')
        target,audit=self.snapshot();self.assertIsNone(target);self.assertEqual(path.read_bytes(),b'existing')
    def test_malformed_bundle_and_missing_bundle_fall_back(self):
        self.bundle.write_text('not json',encoding='utf-8');self.assertIsNone(self.snapshot()[0])
        self.bundle.unlink();self.assertIsNone(self.snapshot()[0])
    def test_cache_client_version_must_match_verified_cli(self):
        with self.assertRaises(ValueError):policy.create_catalog_bundle(self.cache,self.cli,'0.999.0',self.root/'wrong')
        self.assertFalse((self.root/'wrong').exists())
    def test_duplicate_model_ids_rejected_during_preparation(self):
        self.raw['models'].append(self.models[0]);self.cache.write_text(json.dumps(self.raw),encoding='utf-8')
        with self.assertRaises(ValueError):policy.create_catalog_bundle(self.cache,self.cli,'0.160.1',self.root/'duplicate')
    def test_preparing_existing_bundle_never_overwrites_it(self):
        before=self.bundle.read_bytes()
        with self.assertRaises(FileExistsError):policy.create_catalog_bundle(self.cache,self.cli,'0.160.1',self.bundle.parent)
        self.assertEqual(self.bundle.read_bytes(),before)
    def test_cancellation_is_not_converted_to_a_catalog_fallback(self):
        from localmm_rag.cancellation import RequestCancelled
        with patch.object(policy,'checkpoint',side_effect=RequestCancelled()):
            with self.assertRaises(RequestCancelled):self.snapshot()

    def fallback(self,path,bundle=None):
        from localmm_rag.codex_fallback import CodexFallback
        try:return CodexFallback(path,catalog_bundle=bundle)
        except TypeError:self.fail('CodexFallback does not accept a per-job catalog bundle')
    def fake_generation(self,fallback,observed,choice=None):
        def command(job,schema,output,images,**options):
            observed.append(options)
            target=fallback.jobs/job.split('/')[-1]/'answer.json'
            script="import pathlib,sys; pathlib.Path(sys.argv[1]).write_text('{\"ok\":true}',encoding='utf-8'); print('{\"type\":\"turn.completed\",\"usage\":{\"input_tokens\":11,\"output_tokens\":3}}')"
            return [sys.executable,'-I','-B','-X','utf8','-c',script,str(target)]
        image=self.root/'original.png';image.write_bytes(b'exact original pixels')
        with patch('localmm_rag.codex_fallback.codex_command',side_effect=command):
            return fallback.generate('固定规则','问题与完整原文',{'type':'object'},
                [{'path':str(image),'sha256':hashlib.sha256(image.read_bytes()).hexdigest()}],choice=choice)
    def test_optional_command_preserves_read_only_model_effort_and_stdin(self):
        from localmm_rag.codex_fallback import codex_command
        try:cmd=codex_command('/mnt/d/job','/mnt/d/schema','/mnt/d/out',[],catalog_path='/mnt/d/job/model_catalog.json')
        except TypeError:self.fail('Command cannot carry the per-job catalog')
        self.assertIn('model_catalog_json="/mnt/d/job/model_catalog.json"',cmd)
        self.assertIn('read-only',cmd);self.assertIn('gpt-6.1-sol',cmd);self.assertEqual(cmd[-1],'-')
        self.assertFalse(any('model_instructions_file' in v for v in cmd))
    def test_real_subprocess_preserves_all_model_inputs_and_original_choice(self):
        baseline=self.fallback(self.root/'baseline');candidate=self.fallback(self.root,self.bundle)
        seen=[];old=self.fake_generation(baseline,seen,choice=self.choice)
        new=self.fake_generation(candidate,seen,choice=self.choice)
        self.assertNotIn('catalog_path',seen[0]);self.assertIn('catalog_path',seen[1])
        self.assertEqual(old['prompt_sha256'],new['prompt_sha256']);self.assertEqual(old['schema_sha256'],new['schema_sha256'])
        self.assertEqual(old['source_input_sha256'],new['source_input_sha256']);self.assertEqual(old['images'],new['images'])
        self.assertEqual(new['model'],self.choice['model']);self.assertTrue(new['catalog_snapshot']['applied'])
        self.assertEqual(new['usage'],{'input_tokens':11,'output_tokens':3})
    def test_invalid_bundle_still_executes_old_command_once_and_records_reason(self):
        self.bundle.write_text('damaged',encoding='utf-8')
        fallback=self.fallback(self.root,self.bundle);seen=[];trace=self.fake_generation(fallback,seen)
        self.assertEqual(len(seen),1);self.assertNotIn('catalog_path',seen[0]);self.assertFalse(trace['catalog_snapshot']['applied'])
        self.assertEqual(json.loads(trace['content']),{'ok':True})
    def test_cancel_keeps_raw_input_and_does_not_start_cli(self):
        from localmm_rag.cancellation import CancelRegistry,cancellation_scope,RequestCancelled
        fallback=self.fallback(self.root,self.bundle);registry=CancelRegistry()
        control={'request_id':'1'*32,'cancel_token':'2'*64};token=registry.start(control);registry.cancel(control)
        with patch('localmm_rag.codex_fallback.codex_command') as command,cancellation_scope(token):
            with self.assertRaises(RequestCancelled) as failure:fallback.generate('规则','原始问题',{'type':'object'})
        command.assert_not_called();self.assertIn('catalog_snapshot',failure.exception.codex_trace)
        job=next(fallback.jobs.iterdir());self.assertEqual((job/'source_input.txt').read_text(encoding='utf-8'),'原始问题')
        self.assertTrue((job/'manifest.json').is_file())
    def test_catalog_command_executes_the_exact_cli_that_was_bound(self):
        from localmm_rag.codex_fallback import codex_command,wsl_path
        seen=[];trace=self.fake_generation(self.fallback(self.root,self.bundle),seen)
        self.assertTrue(trace['catalog_snapshot']['applied'])
        self.assertEqual(seen[0].get('cli_path'),wsl_path(self.cli.resolve()))
        cmd=codex_command('/mnt/d/job','/mnt/d/schema','/mnt/d/out',[],
            catalog_path='/mnt/d/job/model_catalog.json',cli_path='/mnt/d/another-root/codex-linux/bin/codex')
        self.assertIn('/mnt/d/another-root/codex-linux/bin/codex',cmd)
        self.assertIn('CODEX_HOME=/mnt/d/another-root/codex-linux/home',cmd)
        self.assertEqual(sum(x.startswith('CODEX_HOME=') for x in cmd),1)
    def test_source_fingerprint_binds_the_bytes_actually_parsed(self):
        before=self.cache.read_bytes();original=policy._sha
        def race(path):
            if path==self.cli:self.cache.write_text('{}',encoding='utf-8')
            return original(path)
        with patch.object(policy,'_sha',side_effect=race):
            bundle=policy.create_catalog_bundle(self.cache,self.cli,'0.160.1',self.root/'racing')
        manifest=json.loads(bundle.read_text(encoding='utf-8'))
        self.assertEqual(manifest['source_cache_sha256'],hashlib.sha256(before).hexdigest())
    def test_extreme_timezone_dates_fall_back_without_overflow(self):
        for value in ('0001-01-01T00:00:00+01:00','9999-12-31T23:59:59-01:00'):
            self.alter('fetched_at',value)
            try:target,audit=self.snapshot()
            except Exception as error:self.fail('Malformed date escaped fallback: '+type(error).__name__)
            self.assertIsNone(target)
    def test_excessively_nested_json_is_a_failed_optimization(self):
        self.bundle.write_text('['*1100+'0'+']'*1100,encoding='utf-8')
        try:target,audit=self.snapshot()
        except Exception as error:self.fail('Malformed JSON escaped fallback: '+type(error).__name__)
        self.assertIsNone(target)

if __name__=='__main__':unittest.main()
