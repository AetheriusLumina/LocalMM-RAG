"""Presentation enriches cited evidence without turning it into visual certification."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.supplements import build_supplements,source_formula_blocks,source_companion_images
from localmm_rag.evidence import allowed_asset_paths

class SupplementTests(unittest.TestCase):
    def test_inline_math_preparation_preserves_non_math_and_existing_markup(self):
        from localmm_rag.supplements import format_answer_math

        source=r'试验 $V<V_g$ 和 $F$，售价 $5 到 $20。代码 `$a=b$`，$$x=y$$、\(b=c\)、$\href{https://example.com}{a}$。'
        expected=r'试验 \(V<V_g\) 和 \(F\)，售价 $5 到 $20。代码 `$a=b$`，$$x=y$$、\(b=c\)、$\href{https://example.com}{a}$。'
        self.assertEqual(format_answer_math(source),expected)

    def test_plain_formula_in_saved_followup_keeps_labels_conditions_and_citations(self):
        from localmm_rag.supplements import format_answer_math

        source=('当备用记录缺失且设备日志无法确定气压曲线跳变原因时，不允许填写估算值，应将异常值留空并标记待核。 [E1]\n\n'
                '在备用记录缺失的情况下，不能使用双传感器对照公式（Δp = p_main - p_backup）来估算读数。 [E1]')
        expected=source.replace('Δp = p_main - p_backup',r'\(\Delta p = p_{\mathrm{main}} - p_{\mathrm{backup}}\)')
        self.assertEqual(format_answer_math(source),expected)
        self.assertEqual(format_answer_math(expected),expected)
        self.assertEqual(format_answer_math('温差公式(T_d=T_1−T_2)。'),
                         r'温差公式(\(T_{d}=T_{1}−T_{2}\))。')

    def test_bare_formula_leaves_ambiguous_and_markdown_content_intact(self):
        from localmm_rag.supplements import format_answer_math

        formula='公式（Δp = p_main - p_backup）'
        for text in ('文件 p_main、变量 p_backup 与 [E1]。','普通说明（file_name = a_b）',
                     '公式（Δp = p_main - ）','公式（x_1 == y_2）','公式（x_1 = y_2.root）',
                     '    '+formula,'\t'+formula,'~~~\n'+formula+'\n~~~',
                     '`'+formula+'`','```\n'+formula+'\n```',
                     '[查看'+formula+'](/docs/p_main)','[引用](/a/'+formula+')',
                     r'C:\tmp\\'+formula,'https://example.test/'+formula,
                     '<code>'+formula+'</code>','$$x_1 = y_2$$',r'\(x_1 = y_2\)'):
            with self.subTest(text=text):
                self.assertEqual(format_answer_math(text),text)

    def test_rainfall_formula_in_saved_answers_preserves_explanation_units_and_citations(self):
        from localmm_rag.supplements import format_answer_math

        answers=(
            '主站雨量 8 毫米、备用站 5 毫米时，差值为 3 毫米。 [E1]\n\n'
            '差值计算公式为：主站雨量减去备用站雨量（ΔR = R_m - R_b），单位仍为毫米。 [E1]',
            '当站点记录的降水量缺测时，应将差值留空，不能把缺测当作零。 [E1]\n\n'
            '该规定适用于主站与备用站记录复核场景，差值计算公式为 ΔR = R_m - R_b（单位：毫米）。 [E1]',
            '差值的计算方法是主站雨量减去备用站雨量（ΔR = R_m - R_b），单位仍为毫米。 [E1]',
        )
        for answer in answers:
            with self.subTest(answer=answer):
                result=format_answer_math(answer)
                self.assertEqual(result,answer.replace('ΔR = R_m - R_b',r'\(\Delta R = R_{m} - R_{b}\)'))
                self.assertEqual(format_answer_math(result),result)
        self.assertEqual(format_answer_math('关系式为 x_i = y_j + 1.5 [E2]'),
                         r'关系式为 \(x_{i} = y_{j} + 1.5\) [E2]')

    def test_named_bare_equation_never_typesets_part_of_an_unsupported_expression(self):
        from localmm_rag.supplements import format_answer_math

        for text in ('公式为 x_i = y_j +','等式为 x_i = y_j = z_i','公式为 x_i = y_j.foo',
                     '方程为 x_i = y_j (z_k)','公式为 x_i = y_j（z_k）','等式为 x_i = y_j * z_k',
                     '公式为 x_i = y_j + 1.2.3','公式为 x_i = y_j + (z_k)','公式为 x_i = y_j / z_k',
                     '公式为（x_i = y_j)','公式为 x_i == y_j','价格公式为 $5 到 $20',
                     '[E1](公式为（x_i = y_j）)','文件名 x_i = y_j。','公式见前文。另存变量（x_i = y_j）。'):
            with self.subTest(text=text):
                self.assertEqual(format_answer_math(text),text)

    def test_existing_source_page_snapshot_can_be_displayed_without_guessing_figure_identity(self):
        source={'chunk_id':'text','book_id':'a','version':'v1','pdf_page_start':13,'pdf_page_end':14}
        target={**source,'chunk_id':'page','pdf_page_end':13,'image_paths':['images/source_pdf_page_0013.png']}
        result=source_companion_images(source,[target,{**target,'image_paths':['images/source_pdf_page_0014.png']},
            {**target,'book_id':'other'}])
        self.assertEqual(list(result),['images/source_pdf_page_0013.png'])
        self.assertEqual(result['images/source_pdf_page_0013.png']['relation'],'source_page')

    def test_referenced_same_page_figure_requires_same_book_and_complete_page_range(self):
        source={'book_id':'a','version':'v1','figure_ids':['图1.3'],'pdf_page_start':7,'pdf_page_end':7}
        target={**source,'chunk_id':'figure','image_paths':['good.png']}
        rows=[target,{**target,'book_id':'b','image_paths':['other-book.png']},
            {**target,'pdf_page_end':8,'image_paths':['outside.png']},
            {**target,'figure_ids':['图1.4','图1.3'],'image_paths':['reverse-reference.png']},
            {**target,'figure_ids':['图1.4'],'image_paths':['unrelated.png']}]
        self.assertEqual(source_companion_images(source,rows),{'good.png':{'chunk_id':'figure','pdf_pages':[7,7],'relation':'referenced_same_page'}})

    def test_undelimited_source_equations_require_original_block_hash(self):
        formula=r'v=\frac{x}{t}'
        block={'type':'equation','pdf_page':7,'text_sha256':hashlib.sha256(formula.encode()).hexdigest()}
        chunk={'text':'说明。\n\n'+formula+'\n\n条件。','source_blocks':[block]}
        extracted=source_formula_blocks(chunk)
        self.assertEqual(extracted,[{'latex':formula,'pdf_page':7,'text_sha256':block['text_sha256']}])
        result=build_supplements([{'id':'E1','pdf_pages':[7,7],'formula_blocks':extracted}],['E1'],lambda e:None,{},'http://localhost')
        self.assertEqual(result['formulas'][0]['latex'],formula)
        chunk['text']='说明。\n\n'+formula+'x'
        self.assertEqual(source_formula_blocks(chunk),[])

    def test_native_formula_uses_its_own_sparse_candidates_and_keeps_context(self):
        block={'type':'equation','pdf_page':4,'text_sha256':hashlib.sha256(b'a=b').hexdigest(),
            'locator_status':'candidate_only','candidate_pdf_pages':[4,7]}
        evidence={'id':'E1','pdf_pages':[2,8],'text':'$$a=b$$','source_kind':'md',
            'source_scope':'temporary_document','locator_kind':'rendered_pdf_candidates',
            'candidate_pdf_pages':[2,4,7,8],
            'formula_blocks':source_formula_blocks({'text':'a=b','source_blocks':[block]})}
        url='http://127.0.0.1/localmm/api/temporary-contexts/'+'a'*32+'/library/sources/lesson/v1/source.pdf'
        result=build_supplements([evidence],['E1'],lambda e:None,{},'http://localhost',pdf_url_for=lambda e:url)
        item=result['formulas'][0]
        self.assertEqual(item['candidate_pdf_pages'],[4,7])
        self.assertEqual(item['locator_status'],'candidate_only')
        self.assertFalse(item['visually_verified'])
        self.assertIn('本次文档公式摘录',result['markdown'])
        self.assertIn('生成PDF候选页4、7（待核验）',result['markdown'])
        self.assertIn(url+'#page=4)',result['markdown'])
        self.assertNotIn(url+'#page=2',result['markdown'])

    def test_unbound_formula_never_links_a_guessed_page(self):
        digest=hashlib.sha256(b'a=b').hexdigest()
        for metadata in (
            {'formula_blocks':[{'latex':'a=b','pdf_page':9,'text_sha256':digest}]},
            {'formula_blocks':[{'latex':'a=b','pdf_page':4,'text_sha256':'0'*64}]},
            {'locator_kind':'rendered_pdf_candidates','candidate_pdf_pages':[3,5],
             'formula_blocks':[{'latex':'a=b','pdf_page':3,'text_sha256':digest,'locator_status':'candidate_only','candidate_pdf_pages':[]}]},
            {'locator_kind':'rendered_pdf_candidates','candidate_pdf_pages':[3,5],
             'formula_blocks':[{'latex':'a=b','pdf_page':3,'text_sha256':digest,'locator_status':'candidate_only','candidate_pdf_pages':[3,4]}]},
        ):
            with self.subTest(metadata=metadata):
                row={'id':'E1','pdf_pages':[3,5],'text':'$$a=b$$',**metadata}
                result=build_supplements([row],['E1'],lambda e:None,{},'http://localhost',pdf_url_for=lambda e:'/source.pdf')
                self.assertEqual(result['formulas'][0]['locator_status'],'unlocated')
                self.assertIn('公式页待核验',result['markdown'])
                self.assertNotIn('#page=',result['markdown'])

    def test_formula_already_in_answer_only_adds_its_source_link(self):
        row={'id':'E1','pdf_pages':[7,8],'formula_blocks':[
            {'latex':'a=b','pdf_page':8,'text_sha256':hashlib.sha256(b'a=b').hexdigest()}]}
        for answer in ('$$a=b$$',r'使用 \(a=b\) 表示。'):
            with self.subTest(answer=answer):
                result=build_supplements([row],['E1'],lambda e:None,{},'http://localhost',
                    answer=answer,pdf_url_for=lambda e:'/source.pdf')
                self.assertIn('/source.pdf#page=8)',result['markdown'])
                self.assertNotIn('$$',result['markdown'])
        result=build_supplements([row],['E1'],lambda e:None,{},'http://localhost',
            answer='`$$a=b$$`',pdf_url_for=lambda e:'/source.pdf')
        self.assertIn('$$\na=b\n$$',result['markdown'])
        result=build_supplements([row],['E1'],lambda e:None,{},'http://localhost',
            answer='使用 $a=b$ 表示。',pdf_url_for=lambda e:'/source.pdf')
        self.assertIn('$$\na=b\n$$',result['markdown'])

    def test_formula_prose_and_generated_view_do_not_hide_a_cited_original_page(self):
        block={'latex':'a=b','pdf_page':7,'text_sha256':hashlib.sha256(b'a=b').hexdigest()}
        bundle=[{'id':'E1','pdf_pages':[3,5],'text':'$$a=b$$'},
            {'id':'E2','pdf_pages':[7,7],'locator_kind':'rendered_pdf_candidates','candidate_pdf_pages':[7],
                'formula_blocks':[{**block,'locator_status':'candidate_only','candidate_pdf_pages':[7]}]},
            {'id':'E3','pdf_pages':[7,8],'formula_blocks':[block]}]
        result=build_supplements(bundle,['E1','E2','E3'],lambda e:None,{},'http://localhost',
            pdf_url_for=lambda e:'/'+e['id']+'.pdf')
        self.assertEqual(len(result['formulas']),1)
        self.assertEqual(result['formulas'][0]['evidence_id'],'E3')
        self.assertIn('/E3.pdf#page=7)',result['markdown'])

    def test_formula_links_do_not_use_the_excerpt_budget(self):
        blocks=[{'latex':latex,'pdf_page':7,'text_sha256':hashlib.sha256(latex.encode()).hexdigest()}
            for latex in ('a=b','b=c','a=c','b=a','c=b')]
        result=build_supplements([{'id':'E1','pdf_pages':[7,7],'formula_blocks':blocks}],['E1'],
            lambda e:None,{},'http://localhost',answer='$$a=b$$ and $$b=c$$',pdf_url_for=lambda e:'/source.pdf')
        self.assertEqual([f['latex'] for f in result['formulas']],['a=b','b=c','a=c','b=a'])
        self.assertEqual(result['markdown'].count('$$'),4)

    def test_incomplete_ocr_math_is_skipped_with_a_reason(self):
        broken=[r'\frac{a}',r'\left(x+1',r'\begin{aligned}a&=b', 'x=1\\',r'x^',r'x^{a',r'10^{-4}^{\circ}']
        for latex in broken:
            with self.subTest(latex=latex):
                result=build_supplements([{'id':'E1','pdf_pages':[1,1],'text':'$$'+latex+'$$'}],
                    ['E1'],lambda e:None,{},'http://127.0.0.1:8770')
                self.assertEqual(result['formulas'],[])
                self.assertTrue(result['skipped'])

    def test_duplicate_bytes_retain_all_source_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for name in ('a.png','b.png'):(root/name).write_bytes(b'same authored bytes')
            paths=allowed_asset_paths([{'image_paths':['a.png','b.png']}],root)
            self.assertEqual(len(paths),2)
            self.assertEqual(len(set(paths.values())),1)

    def test_only_cited_registered_unchanged_images_and_complete_formula_are_shown(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'a.png').write_bytes(b'owned image');(root/'b.png').write_bytes(b'unused')
            sha=hashlib.sha256((root/'a.png').read_bytes()).hexdigest()
            bundle=[{'id':'E1','pdf_pages':[2,2],'text':r'原文 $$ f v_g = \partial \Phi / \partial x $$', 'image_paths':['a.png']},
                {'id':'E2','pdf_pages':[8,8],'text':'不相关','image_paths':['b.png']}]
            result=build_supplements(bundle,['E1'],lambda e:root,{(root/'a.png').resolve():sha},'http://127.0.0.1:8770')
            self.assertEqual(len(result['images']),1);self.assertEqual(result['images'][0]['evidence_id'],'E1')
            self.assertIn('/assets/'+sha,result['markdown'])
            self.assertIn('$$\n',result['markdown']);self.assertIn('未',result['markdown'])
            self.assertFalse(result['formulas'][0]['visually_verified'])
            self.assertNotIn('b.png',result['markdown'])

    def test_path_escape_changed_unregistered_and_duplicate_images_do_not_make_links(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);image=root/'a.png';image.write_bytes(b'changed')
            bundle=[{'id':'E1','pdf_pages':[1,1],'text':'', 'image_paths':['a.png','a.png','../outside.png','missing.png']}]
            result=build_supplements(bundle,['E1'],lambda e:root,{image.resolve():'a'*64},'http://127.0.0.1:8770')
            self.assertEqual(result['images'],[]);self.assertNotIn('![',result['markdown'])
            self.assertTrue(result['skipped'])

    def test_formula_budget_deduplication_and_unsafe_macros_never_rewrite_source(self):
        text=r'$$a=b$$ $$a=b$$ $$\href{https://invalid}{x}$$ $$c=d$$ $$e=f$$ $$unterminated'
        bundle=[{'id':'E1','pdf_pages':[1,1],'text':text,'image_paths':[]}]
        result=build_supplements(bundle,['E1'],lambda e:None,{},'http://127.0.0.1:8770',answer='已写 $$a=b$$')
        self.assertEqual([f['latex'] for f in result['formulas']],['c=d','e=f'])
        self.assertNotIn('href',result['markdown']);self.assertNotIn('unterminated',result['markdown'])
        self.assertEqual(bundle[0]['text'],text)

    def test_no_source_is_no_invented_material_and_attached_pages_avoid_duplicate_figures(self):
        result=build_supplements([],[],lambda e:None,{},'http://127.0.0.1:8770')
        self.assertEqual(result['markdown'],'')
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);image=root/'a.png';image.write_bytes(b'x');sha=hashlib.sha256(b'x').hexdigest()
            row={'id':'E1','book_ref':'book@v1','pdf_pages':[4,5],'text':'','image_paths':['a.png']}
            result=build_supplements([row],['E1'],lambda e:root,{image.resolve():sha},'http://127.0.0.1:8770',attached_pages=[{'book_ref':'book@v1','pdf_page':4}])
            # A chunk spanning multiple pages does not prove which page its
            # extracted figure belongs to: do not suppress it on an overlap.
            self.assertEqual(len(result['images']),1)

if __name__=='__main__':unittest.main()
