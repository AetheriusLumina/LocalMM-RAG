"""Displaying registered source media must not trigger another model call."""
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from test_rescue_engine import fixture
from localmm_rag.engine import RagEngine,requires_visual

class SupplementEngineTests(unittest.TestCase):
    def test_conceptual_chart_uses_do_not_require_pixels_but_explicit_reading_does(self):
        for query in ('天气图为什么使用兰勃特投影？','雷达图的作用有哪些？','厚度图适用于什么分析？'):
            self.assertFalse(requires_visual(query),query)
        for query in ('这张雷达图为什么出现红色回波？','请核对图1.3为什么倾斜','原图中的正负号是什么意思？'):
            self.assertTrue(requires_visual(query),query)

    def test_multibook_binding_keeps_identical_figures_from_both_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);profiles=[];members=[]
            for name in ('a','b'):
                folder=root/name;folder.mkdir();(folder/'f.png').write_bytes(b'identical')
                profile={'book_ref':name,'book_root':folder,'source_path':folder/'source.pdf',
                    'source_sha256':'a'*64,'assets_root':folder,'annotations_path':None}
                profiles.append(profile)
                members.append((profile,SimpleNamespace(chunks={'c':{'image_paths':['f.png']}})))
            legacy=SimpleNamespace(runtime_identity={})
            index=SimpleNamespace(members=members,chunks={},manifest={'books':[]})
            engine=RagEngine.for_books(legacy,profiles,index)
            self.assertEqual(len(engine.assets),1)
            self.assertEqual(len(engine.asset_by_path),2)

    def test_optional_display_failure_keeps_the_answer_and_audit(self):
        engine,retrieval=fixture()
        engine.generator=SimpleNamespace(model='local',generate=Mock(return_value={'content':json.dumps(
            {'status':'answered','claims':[{'text':'教材定义。','evidence_ids':['E1']}]} )}))
        with patch.object(engine,'retrieve',return_value=retrieval),patch('localmm_rag.engine.build_supplements',side_effect=RuntimeError('private path')):
            response=engine._chat('这个概念是什么？',{'trace_id':'display-error','allow_codex':False})
        self.assertIn('教材定义',response['answer'])
        self.assertNotIn('private path',response['answer'])
        self.assertEqual(response['status'],'answered')
        self.assertEqual(response['supplements']['skipped'][0]['error_type'],'RuntimeError')

    def test_local_text_answer_adds_registered_figure_and_formula_with_no_online_or_render(self):
        engine,retrieval=fixture()
        engine.generator=SimpleNamespace(model='local',generate=Mock(return_value={'content':json.dumps(
            {'status':'answered','claims':[{'text':'这是教材中的定义。','evidence_ids':['E1']}]} )}))
        engine.fallback=SimpleNamespace(generate=Mock(side_effect=AssertionError('No Codex for display')))
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);parsed=root/'parsed/mineru4_unpacked';parsed.mkdir(parents=True)
            image=parsed/'figure.png';image.write_bytes(b'authored example');sha=hashlib.sha256(image.read_bytes()).hexdigest()
            engine.book=root;engine.asset_by_path={image.resolve():sha}
            engine.index.chunks['c1'].update(semantic_text='定义。 $$a=b$$',image_paths=['figure.png'])
            record={'trace_id':'display','allow_codex':False}
            with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',side_effect=AssertionError('No render for display')):
                response=engine._chat('这个概念是什么？',record)
            self.assertIn('/assets/'+sha,response['answer'])
            self.assertIn('$$\na=b\n$$',response['answer'])
            self.assertEqual(response['visual_status'],'not_read');self.assertFalse(response['requires_network'])
            self.assertEqual(response['supplements']['images'][0]['evidence_id'],'E1')
            self.assertEqual(engine.generator.generate.call_count,1);engine.fallback.generate.assert_not_called()

    def test_formula_link_uses_verified_source_identity_and_equation_block_page(self):
        engine,retrieval=fixture()
        engine.asset_base_url='http://127.0.0.1:8770'
        identity={'book_id':'book','version':'v1','source_sha256':'a'*64}
        engine.book_profiles={'book@v1':{**identity,'title':'自制教材'}}
        engine.index.chunks['c1'].update(identity,book_ref='book@v1',book_title='自制教材',
            original_chunk_id='c1',pdf_page_start=6,pdf_page_end=8,semantic_text='量的定义。 $$a=b$$',
            text='量的定义。\n\na=b',source_blocks=[{'type':'equation','pdf_page':7,
                'text_sha256':hashlib.sha256(b'a=b').hexdigest()}])
        engine.generator=SimpleNamespace(model='local',generate=Mock(return_value={'content':json.dumps(
            {'status':'answered','claims':[{'text':'这是量的定义。','evidence_ids':['E1']}]} )}))
        with patch.object(engine,'retrieve',return_value=retrieval),patch.object(engine,'_page_assets',side_effect=AssertionError('No render for display')):
            response=engine._chat('这个概念是什么？',{'trace_id':'formula-page','allow_codex':False})
        self.assertEqual(response['sources'][0]['pdf_pages'],[6,8])
        self.assertEqual(response['supplements']['formulas'][0]['pdf_pages'],[7,7])
        source='/library/sources/book/v1/source.pdf#page='
        self.assertIn(source+'6)',response['answer'])
        self.assertIn(source+'7)',response['answer'])
        self.assertNotIn(source,response['_study_body'])
        self.assertFalse(response['supplements']['formulas'][0]['visually_verified'])
        self.assertEqual(engine.generator.generate.call_count,1)

    def test_plain_body_equation_keeps_draft_and_source_candidate_consistent(self):
        engine,retrieval=fixture()
        latex=r'\Delta p = p_{\mathrm{main}} - p_{\mathrm{backup}}'
        claim='不能使用双传感器对照公式（Δp = p_main - p_backup）来估算读数。'
        block={'type':'equation','pdf_page':1,'text_sha256':hashlib.sha256(latex.encode()).hexdigest(),
               'locator_status':'candidate_only','candidate_pdf_pages':[1]}
        identity={'book_id':'book','version':'v1','source_sha256':'a'*64}
        engine.book_profiles={'book@v1':{**identity,'title':'自制教材'}}
        engine.index.chunks['c1'].update(identity,book_ref='book@v1',book_title='自制教材',original_chunk_id='c1',
            text=latex,source_blocks=[block],source_kind='md',locator_kind='rendered_pdf_candidates',candidate_pdf_pages=[1])
        engine.generator=SimpleNamespace(model='local',generate=Mock(return_value={'content':json.dumps(
            {'status':'answered','claims':[{'text':claim,'evidence_ids':['E1']}]})}))
        record={'trace_id':'plain-equation','allow_codex':False}
        with patch.object(engine,'retrieve',return_value=retrieval):
            response=engine._chat('备用记录缺失时应该怎样处理？',record)
        self.assertEqual(record['answer']['answer'],claim+' [E1]')
        self.assertIn(r'\('+latex+r'\)',response['_study_body'])
        self.assertEqual(response['answer'].count(latex),1)
        formula=response['supplements']['formulas'][0]
        self.assertEqual((formula['evidence_id'],formula['locator_status']),('E1','candidate_only'))
        self.assertIn(formula['source_url'],response['answer'])
        self.assertEqual(engine.generator.generate.call_count,1)

if __name__=='__main__':unittest.main()
