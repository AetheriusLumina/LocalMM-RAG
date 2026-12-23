"""Ready/source/render identity for native originals and generated PDF views."""
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
import uuid

import test_native_csv as native_fixture
import test_library_store as store_fixture
from localmm_rag.book_runtime import BookRuntime,CompositeIndex
from localmm_rag.engine import RagEngine
from localmm_rag.library_http import LibraryAPI
from localmm_rag.library_runtime import LibraryRuntime
from localmm_rag.library_store import LibraryStore

class NativeSourceContractTests(unittest.TestCase):
    def prepare(self):
        root=store_fixture.ARTIFACTS/('native_'+uuid.uuid4().hex[:8]);store=LibraryStore(root)
        upload=store.save_upload('table.csv',native_fixture.CSV);task=store.create_task(upload['upload_id'],'Native CSV')
        for state in ('parsing','normalizing','indexing'):store.transition(task['task_id'],state)
        harness=native_fixture.NativeCsvPipelineTests();fixture=harness.prepare();fixture.book=Path(task['attempt_root'])
        manifest=harness.invoke(fixture)
        return store,task,manifest
    def test_native_original_and_rendered_pdf_are_independently_bound(self):
        store,task,manifest=self.prepare();book=store.register_book(task['task_id'],manifest)
        runtime=BookRuntime(SimpleNamespace(work_root=store.root,assets={}),store)
        source,digest=runtime.source_pdf(book['book_id'],book['version'])
        self.assertEqual(digest,manifest['source_pdf_sha256']);self.assertTrue(source.read_bytes().startswith(b'%PDF'))
        original,original_digest,kind=runtime.source_original(book['book_id'],book['version'])
        self.assertEqual(original.read_bytes(),native_fixture.CSV);self.assertEqual(original_digest,manifest['source_sha256']);self.assertEqual(kind,'csv')
    def test_rendered_digest_and_conversion_proof_cannot_be_substituted(self):
        for key in ('source_pdf_sha256','locator_kind'):
            store,task,manifest=self.prepare();changed=copy.deepcopy(manifest)
            changed[key]='0'*64 if key.endswith('sha256') else 'pdf_page'
            with self.subTest(key=key),self.assertRaises(ValueError):store.register_book(task['task_id'],changed)
    def test_original_or_derived_mutation_invalidates_ready_source(self):
        for artifact in ('source','rendered_pdf'):
            store,task,manifest=self.prepare();store.register_book(task['task_id'],manifest)
            path=Path(task['attempt_root'])/manifest['artifacts'][artifact]['path'];path.write_bytes(path.read_bytes()+b'changed')
            with self.subTest(artifact=artifact),self.assertRaises(ValueError):store.list_books()
    def test_store_checks_normalized_cells_before_accepting_corpus_proofs(self):
        store,task,manifest=self.prepare();descriptor=manifest['artifacts']['normalized']
        path=Path(task['attempt_root'])/descriptor['path'];doc=json.loads(path.read_text(encoding='utf-8'))
        doc['pages'][0]['blocks'][0]['text']='站点,数值,说明\n南京,999.0,changed\n'
        payload=json.dumps(doc,ensure_ascii=False).encode();path.write_bytes(payload)
        descriptor.update(sha256=hashlib.sha256(payload).hexdigest(),bytes=len(payload))
        with self.assertRaisesRegex(ValueError,'Native normalized'):store.register_book(task['task_id'],manifest)
    def test_native_source_lines_do_not_claim_original_pdf_pages(self):
        store,task,manifest=self.prepare();book=store.register_book(task['task_id'],manifest)
        runtime=BookRuntime(SimpleNamespace(work_root=store.root,assets={}),store);profile=runtime._profile(book)
        engine=RagEngine.__new__(RagEngine);engine.book_profiles={profile['book_ref']:profile}
        evidence={'id':'E1','pdf_pages':[1,1],'book_ref':profile['book_ref'],
            'book_id':book['book_id'],'version':book['version'],'source_sha256':book['source_sha256']}
        line=engine._source_line(evidence,'http://127.0.0.1:8770')
        self.assertIn('CSV渲染PDF页1',line);self.assertIn('source.original',line)
        metadata=engine._profile_evidence(profile)
        self.assertEqual(metadata['locator_kind'],'rendered_pdf_page')
        self.assertEqual(metadata['source_pdf_sha256'],manifest['source_pdf_sha256'])
    def test_capability_is_opt_in_and_intersects_upload_policy(self):
        root=store_fixture.ARTIFACTS/('cap_'+uuid.uuid4().hex[:8]);store=LibraryStore(root)
        for configured,expected in ((False,['pdf']),(True,['csv','pdf'])):
            runtime=LibraryRuntime(store,root,None,**({'native_pdf_renderer':lambda *a:b''} if configured else {}))
            self.assertEqual(sorted(runtime.ready_extensions),expected)
            code,payload=LibraryAPI(runtime).dispatch('GET','/library')
            self.assertEqual(code,200);self.assertEqual(payload['limits']['supported_extensions'],expected)
    def test_generated_view_identity_reaches_complete_model_evidence(self):
        from localmm_rag.evidence import evidence_bundle
        store,task,manifest=self.prepare();book=store.register_book(task['task_id'],manifest)
        profile=BookRuntime(SimpleNamespace(work_root=store.root,assets={}),store)._profile(book)
        chunks=[json.loads(line) for line in (Path(task['attempt_root'])/manifest['artifacts']['corpus']['path']).read_text(encoding='utf-8').splitlines()]
        index=SimpleNamespace(chunks={c['chunk_id']:c for c in chunks},manifest={},source_sha=manifest['artifacts']['corpus']['sha256'])
        evidence=evidence_bundle(CompositeIndex([(profile,index)]).chunks.values())[0]
        self.assertEqual(evidence['locator_kind'],'rendered_pdf_page');self.assertEqual(evidence['source_kind'],'csv')
        self.assertEqual(evidence['source_sha256'],manifest['source_sha256'])
        self.assertEqual(evidence['source_pdf_sha256'],manifest['source_pdf_sha256'])
        from localmm_rag.evidence import allowed_asset_paths
        from localmm_rag.supplements import build_supplements
        assets=allowed_asset_paths(index.chunks.values(),profile['assets_root'])
        supplement=build_supplements([evidence],['E1'],lambda e:profile['assets_root'],assets,'http://127.0.0.1:8770')
        self.assertIn('CSV生成视图',supplement['markdown'])
    def test_codex_instruction_does_not_call_generated_views_original_pages(self):
        from localmm_rag import codex_fallback
        self.assertTrue(hasattr(codex_fallback,'attachment_rule'),'Missing generated-view image instruction')
        rule=codex_fallback.attachment_rule([{'locator_kind':'rendered_pdf_page','source_kind':'csv'}])
        self.assertIn('生成',rule);self.assertNotEqual(rule,codex_fallback.attachment_rule([]))

class NativeCliTests(unittest.TestCase):
    def test_renderer_option_is_passed_in_both_bootstrap_modes(self):
        from unittest.mock import patch
        from localmm_rag import server
        for library_only in (False,True):
            args=['localmm','--work-root','unused','--library-root','library','--native-render-container','localmm-mineru-api']+(['--library-only','--reranker-path','unused','--tools-root',str(native_fixture.fixtures.TOOLS)] if library_only else [])
            if not library_only:
                args+=['--book-root','sample','--source-pdf','source.pdf','--source-annotations','binding.json']
            with self.subTest(library_only=library_only),patch('sys.argv',args),patch.object(server,'RagEngine') as legacy,patch('localmm_rag.library_bootstrap.create_library_engine'),patch.object(server,'serve') as serve:
                try:
                    server.main()
                    if not library_only:
                        self.assertEqual(str(legacy.call_args.kwargs['book_root']),'sample')
                        self.assertEqual(str(legacy.call_args.kwargs['source_pdf']),'source.pdf')
                        self.assertEqual(str(legacy.call_args.kwargs['source_annotations']),'binding.json')
                except SystemExit:self.fail('Native renderer CLI option missing')
                self.assertEqual(serve.call_args.kwargs['library_options']['native_pdf_renderer'].container,'localmm-mineru-api')

if __name__=='__main__':unittest.main()
