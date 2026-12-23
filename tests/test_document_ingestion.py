"""Native import must bind original/AST/view and retain candidate provenance."""
import hashlib
import inspect
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_ingestion as fixtures
from test_native_document import ast_fixture


class DocumentIngestionTests(unittest.TestCase):
    def prepare(self):
        f=fixtures.IngestionTests('test_pdf_without_images_has_complete_fingerprinted_ready_manifest');f.setUp()
        f.source=f.root/'source.md'
        f.source.write_text('原生测试，不是实况。\n\n|条件|值|\n|---|---|\n|仅当C|-12.5|\n\n$$u=\\frac{\\Delta x}{\\Delta t}$$\n\n条件见脚注[^c]\n\n[^c]: 仅当C成立，不可省略。\n',encoding='utf-8')
        return f
    def invoke(self,f):
        self.assertIn('native_document_converter',inspect.signature(f.api.ingest_source).parameters,'Native document ingestion option missing')
        def converter(source,audit):
            audit.mkdir(parents=True);(audit/'assets').mkdir()
            ast=audit/'ast.json';ast.write_text(json.dumps(ast_fixture(),ensure_ascii=False),encoding='utf-8')
            pdf=audit/'view.pdf';pdf.write_bytes(fixtures.owned_pdf(2))
            nav=audit/'navigation.json';nav.write_text(json.dumps({'schema_version':'localmm.native-view-navigation.v1',
                'source_pdf_sha256':f.api.sha256_file(pdf),'source_ast_sha256':f.api.sha256_file(ast),'page_count':2,
                'page_candidates':{},'record_states':{},'images':{},'all_pages_candidates_only':True,
                'formula_visual_verified':False,'original_pagination_verified':False}),encoding='utf-8')
            stopped={'container':'owned-test','exited':True,'image_id':'fixture','network_mode':'none','readonly_rootfs':True}
            f.api._write(audit/'container_stopped.json',stopped)
            result={'source_kind':'md','source_sha256':f.api.sha256_file(source),'source_pdf_sha256':f.api.sha256_file(pdf),
                'native_ast_sha256':f.api.sha256_file(ast),'ast_path':str(ast),'pdf_path':str(pdf),'assets_root':str(audit/'assets'),
                'image_paths':{},'navigation_path':str(nav),'source_check':{'extra_text':[]},'candidate_only':True}
            f.api._write(audit/'RESULT.json',result)
            return result
        def count(source,executable=None,record_path=None):
            f.api._write(record_path,{'page_count':2,'source_sha256':f.api.sha256_file(source)});return 2
        def source_audit(source,audit,**kwargs):
            # Independent authored ORIGINAL expectations. Never derive these
            # from ast_fixture(), which fault-injection tests deliberately corrupt.
            from localmm_rag.native_markdown_audit import worker_sha
            return {'schema_version':'localmm.original-markdown-audit.v1','source_sha256':hashlib.sha256(source).hexdigest(),
                'parser':'markdown-it-py','parser_version':'4.2.0','worker_sha256':worker_sha(),
                'body_segments':['原生测试，不是实况。','条件见脚注'],
                'tables':[[[{'segments':['条件']},{'segments':['值']}],[{'segments':['仅当C']},{'segments':['-12.5']}]]],
                'images':[],'math':[r'u=\frac{\Delta x}{\Delta t}'],'notes':[{'label':'c','segments':['仅当C成立，不可省略。']}],'code_blocks':[]}
        with patch.object(f.api,'_count_pdf_pages',side_effect=count),patch.object(f.api,'_embedding_json',side_effect=f.embedding),\
             patch('localmm_rag.native_markdown_audit.collect_markdown_audit',side_effect=source_audit),\
             patch.object(f.api,'_provider_class',side_effect=AssertionError('Native docs must not be re-recognized by MinerU')):
            return f.api.ingest_source(f.source,f.book,'owned-book','Owned native',tools_root=fixtures.TOOLS,
                expected_embedding_digest=fixtures.DIGEST,native_document_converter=converter)
    def test_native_ast_view_and_indexes_have_separate_bound_identity(self):
        f=self.prepare();manifest=self.invoke(f)
        self.assertEqual((manifest['source_kind'],manifest['locator_kind']),('md','rendered_pdf_candidates'))
        self.assertNotEqual(manifest['source_sha256'],manifest['source_pdf_sha256'])
        self.assertTrue({'native_ast','native_navigation','conversion_proof','rendered_pdf','rendered_pdf_counter'}<=set(manifest['artifacts']))
        self.assertFalse(manifest['checks']['source_pages_verified'])
        chunks=[json.loads(line) for line in (f.book/manifest['artifacts']['corpus']['path']).read_text(encoding='utf-8').splitlines()]
        self.assertTrue(all(c['locator_kind']=='rendered_pdf_candidates' and c['candidate_pdf_pages']==[1,2] for c in chunks))
        self.assertTrue(any('不可省略' in c['text'] for c in chunks))
    def test_derived_native_markdown_is_fingerprinted_as_a_derived_artifact(self):
        f=self.prepare();manifest=self.invoke(f)
        self.assertIn('native_markdown',manifest['artifacts'])
        proof=json.loads((f.book/manifest['artifacts']['conversion_proof']['path']).read_text(encoding='utf-8'))
        self.assertEqual(proof['native_markdown_sha256'],manifest['artifacts']['native_markdown']['sha256'])
    def test_default_does_not_enable_native_documents_without_configured_converter(self):
        from localmm_rag.library_store import LibraryStore
        from localmm_rag.library_runtime import LibraryRuntime
        for configured in (False,True):
            f=self.prepare();store=LibraryStore(f.root/'library')
            runtime=LibraryRuntime(store,f.root,None,**({'native_document_converter':lambda *a:None} if configured else {}))
            self.assertEqual(set(runtime.ready_extensions),{'pdf','md','docx'} if configured else {'pdf'})
    def registered_candidate(self):
        from localmm_rag.library_store import LibraryStore
        f=self.prepare();store=LibraryStore(f.root/'library',supported_extensions={'pdf','md','docx'})
        upload=store.save_upload('owned.md',f.source.read_bytes());task=store.create_task(upload['upload_id'],'Owned native')
        for state in ('parsing','normalizing','indexing'):store.transition(task['task_id'],state)
        f.book=Path(task['attempt_root']);manifest=self.invoke(f)
        return f,store,task,manifest
    def test_ready_store_and_source_profile_recheck_native_documents(self):
        from localmm_rag.book_runtime import BookRuntime
        f,store,task,manifest=self.registered_candidate();book=store.register_book(task['task_id'],manifest)
        profile=BookRuntime(SimpleNamespace(work_root=f.root,assets={}),store)._profile(book)
        self.assertEqual(profile['locator_kind'],'rendered_pdf_candidates')
        self.assertEqual(profile['source_path'].suffix,'.pdf');self.assertEqual(profile['original_source_path'].suffix,'.md')
    def test_forged_normalized_footnote_cannot_pass_with_updated_file_hash(self):
        f,store,task,manifest=self.registered_candidate()
        item=manifest['artifacts']['normalized'];path=f.book/item['path'];document=json.loads(path.read_text(encoding='utf-8'))
        for page in document['pages']:
            for block in page['blocks']:
                if block['type']=='page_footnote':block['text']='forged missing condition'
        path.write_text(json.dumps(document,ensure_ascii=False),encoding='utf-8')
        item.update(sha256=f.api.sha256_file(path),bytes=path.stat().st_size)
        with self.assertRaisesRegex(ValueError,'Normalized native content'):
            store.register_book(task['task_id'],manifest)
    def test_lossy_md_producer_cannot_register_ready_despite_consistent_hashes(self):
        bad=ast_fixture();bad['blocks'][1]={'t':'Para','c':[{'t':'Str','c':'条件 值 仅当C -12.5'}]}
        bad['blocks'][2]['c'][0]['c'][1]='WRONG_FORMULA'
        with patch('test_document_ingestion.ast_fixture',return_value=bad):
            with self.assertRaisesRegex(self.prepare().api.IngestionError,'formula|table|Markdown'):
                self.registered_candidate()


class CandidateProvenanceTests(unittest.TestCase):
    def chunk(self):
        return {'chunk_id':'x','original_chunk_id':'x','book_id':'b','version':'v1','book_ref':'b@v1','book_title':'Owned',
            'source_sha256':'a'*64,'source_pdf_sha256':'b'*64,'pdf_page_start':1,'pdf_page_end':3,'semantic_text':'仅当C成立。',
            'source_kind':'docx','locator_kind':'rendered_pdf_candidates','locator_status':'candidate_only',
            'candidate_pdf_pages':[1,3],'native_ast_pointers':['/blocks/0']}
    def test_complete_model_evidence_retains_candidate_metadata(self):
        from localmm_rag.evidence import evidence_bundle
        result=evidence_bundle([self.chunk()])[0]
        self.assertEqual(result.get('candidate_pdf_pages'),[1,3]);self.assertEqual(result.get('locator_status'),'candidate_only')
    def test_source_line_warns_and_links_original_document(self):
        from localmm_rag.engine import RagEngine
        engine=object.__new__(RagEngine);c=self.chunk()
        engine.book_profiles={'b@v1':{'book_id':'b','version':'v1','source_sha256':'a'*64,'title':'Owned',
            'locator_kind':'rendered_pdf_candidates','source_kind':'docx'}}
        from localmm_rag.evidence import evidence_bundle
        line=engine._source_line(evidence_bundle([c])[0],'http://127.0.0.1:8770')
        self.assertIn('候选',line);self.assertIn('待核验',line);self.assertIn('source.original',line)
    def test_codex_does_not_call_candidate_views_original_textbook_pages(self):
        from localmm_rag.codex_fallback import attachment_rule
        rule=attachment_rule([{'source_kind':'docx','locator_kind':'rendered_pdf_candidates'}])
        self.assertIn('候选',rule);self.assertIn('生成',rule)
    def test_notes_keep_candidate_flag_and_explicit_warning(self):
        from localmm_rag.learning_notes import _anchor,_markdown
        from localmm_rag.evidence import evidence_bundle
        c=self.chunk();source=_anchor(c,evidence_bundle([c])[0])
        self.assertEqual(source.get('candidate_pdf_pages'),[1,3])
        text=_markdown({'state':'pending','question':'Owned','answer':'待核验。','sources':[source],'note_id':'n','trace_id':'t'})
        self.assertIn('候选',text);self.assertIn('待核验',text)
        self.assertIn('1、3',text);self.assertNotIn('1–3',text)
    def test_candidate_navigation_retains_discrete_pages_without_exact_page_text(self):
        from localmm_rag.native_document import normalize_native
        from localmm_rag.corpus_v2 import build_chunks
        from localmm_rag.navigation import NavigationIndex
        from localmm_rag.rescue import append_page_evidence,build_rescue_context,public_navigation
        ast={'pandoc-api-version':[1,23,1,2],'meta':{},'blocks':[{'t':'Para','c':[{'t':'Str','c':'native source text'}]}]}
        for pages in ([1,3],[1,2,3]):
            with self.subTest(pages=pages):
                doc=normalize_native(ast,source_kind='md',book_id='b',title='Owned',page_count=3,
                    page_candidates={'/blocks/0':pages},original_path='source/x.md',pdf_path='source/view.pdf',
                    ast_path='parsed/ast.json',markdown_path='parsed/native.md',image_paths={})
                index=NavigationIndex(build_chunks(doc))
                self.assertEqual(sorted(p for book,p in index.pages),pages)
                public=public_navigation(build_rescue_context(index,'native source text',{},[next(iter(index.chunks))]))
                self.assertEqual(sorted({c['pdf_page'] for c in public['candidates']}),pages)
                self.assertTrue(all(c['candidate_pdf_pages']==pages and c['preview_scope']=='native_unbound_candidate_excerpt' for c in public['candidates']))
                self.assertIn('not page-bound',public['scope'])
                added=append_page_evidence([],index,[('b',1)])[0]
                self.assertEqual(added.get('candidate_pdf_pages'),pages)
                self.assertEqual(added['locator_status'],'candidate_only')
                self.assertNotIn('Complete source-bound',added['reading_scope'])
                self.assertEqual(added['text'],'native source text')
    def test_attachment_selector_uses_actual_candidate_list_instead_of_bounds(self):
        from localmm_rag.engine import RagEngine
        engine=object.__new__(RagEngine);engine.book_profiles={'b@v1':{}};selected=[]
        engine._render_pages=lambda pages,bundle,deadline=None:selected.extend(pages) or []
        engine._page_assets([{'book_ref':'b@v1','pdf_pages':[1,3],'candidate_pdf_pages':[1,3],'locator_kind':'rendered_pdf_candidates'}])
        self.assertEqual(selected,[('b@v1',1),('b@v1',3)])


class NativeDocumentCliTests(unittest.TestCase):
    def test_explicit_component_configuration_reaches_both_bootstrap_modes(self):
        from localmm_rag import server
        for library_only in (False,True):
            args=['localmm','--work-root','unused','--library-root','library','--native-document-pandoc-root','owned-tools']
            if library_only:args+=['--library-only','--reranker-path','unused','--tools-root',str(fixtures.TOOLS)]
            if not library_only:
                args+=['--book-root','sample','--source-pdf','source.pdf','--source-annotations','binding.json']
            with self.subTest(library_only=library_only),patch('sys.argv',args),patch.object(server,'RagEngine') as legacy,\
                 patch('localmm_rag.library_bootstrap.create_library_engine'),patch.object(server,'serve') as serve,\
                 patch('localmm_rag.document_converter.DockerDocumentConverter') as converter:
                try:
                    server.main()
                    if not library_only:
                        self.assertEqual(str(legacy.call_args.kwargs['book_root']),'sample')
                        self.assertEqual(str(legacy.call_args.kwargs['source_pdf']),'source.pdf')
                        self.assertEqual(str(legacy.call_args.kwargs['source_annotations']),'binding.json')
                except SystemExit:self.fail('Native document CLI configuration missing')
                self.assertIs(serve.call_args.kwargs['library_options']['native_document_converter'],converter.return_value)


if __name__=='__main__':unittest.main()
