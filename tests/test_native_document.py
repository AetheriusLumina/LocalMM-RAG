"""Native structure preservation and honest generated-view candidate locators."""
import copy
import importlib.util
import io
import json
import unittest
import zipfile


def ast_fixture():
    plain=lambda value:{'t':'Plain','c':[{'t':'Str','c':value}]}
    attr=['',[],[]]
    def cell(value):return [attr,{'t':'AlignDefault'},1,1,[plain(value)]]
    def row(values):return [attr,[cell(value) for value in values]]
    table={'t':'Table','c':[attr,[None,[]],[[{'t':'AlignDefault'},{'t':'ColWidthDefault'}]]*2,
        [attr,[row(['条件','值'])]],[[attr,0,[],[row(['仅当C','-12.5'])]]],[attr,[]]]}
    return {'pandoc-api-version':[1,23,1,2],'meta':{},'blocks':[
        {'t':'Para','c':[{'t':'Str','c':'原生测试，不是实况。'}]},table,
        {'t':'Para','c':[{'t':'Math','c':[{'t':'DisplayMath'},r'u=\frac{\Delta x}{\Delta t}']}]},
        {'t':'Para','c':[{'t':'Str','c':'条件见脚注'},{'t':'Note','c':[plain('仅当C成立，不可省略。')]}]}]}


def docx_fixture(extra_document='', header='页眉条件不可省略'):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><w:body><w:p><w:r><w:t>原生测试</w:t></w:r><m:oMath><m:r><m:t>u</m:t></m:r></m:oMath></w:p>'+extra_document+'</w:body></w:document>')
        z.writestr('word/header1.xml','<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>'+header+'</w:t></w:r></w:p></w:hdr>')
    return out.getvalue()


class NativeDocumentTests(unittest.TestCase):
    def api(self):
        self.assertIsNotNone(importlib.util.find_spec('localmm_rag.native_document'),'Native document adapter missing')
        from localmm_rag import native_document
        return native_document
    def document(self, pages=None):
        return self.api().normalize_native(ast_fixture(),source_kind='md',book_id='owned',title='Owned',
            page_count=3,page_candidates=pages or {},original_path='source/source.md',pdf_path='source/view.pdf',
            ast_path='parsed/native/ast.json',markdown_path='parsed/native/native.md',image_paths={})
    def test_original_formula_table_and_footnote_are_all_indexable(self):
        document=self.document()
        blocks=[b for p in document['pages'] for b in p['blocks']]
        self.assertTrue(any(b['type']=='equation' and b['text']==r'u=\frac{\Delta x}{\Delta t}' for b in blocks))
        self.assertTrue(any(b['type']=='table' and b['native_cells']==[['条件','值'],['仅当C','-12.5']] for b in blocks))
        self.assertTrue(any(b['type']=='page_footnote' and '不可省略' in b['text'] for b in blocks))
    def test_unknown_pages_keep_all_view_candidates_without_claiming_exact_page(self):
        document=self.document()
        self.assertEqual(document['source']['locator_kind'],'rendered_pdf_candidates')
        blocks=[b for p in document['pages'] for b in p['blocks']]
        self.assertTrue(all(b['candidate_pdf_pages']==[1,2,3] and b['locator_status']=='candidate_only' for b in blocks))
        self.assertTrue(all(p['printed_page'] is None for p in document['pages']))
    def test_candidate_identity_survives_real_corpus_builder(self):
        from localmm_rag.corpus_v2 import build_chunks,audit_coverage
        document=self.document();chunks=build_chunks(document)
        self.assertTrue(audit_coverage(document,chunks)['passed'])
        self.assertTrue(all(c.get('locator_kind')=='rendered_pdf_candidates' for c in chunks))
        self.assertTrue(all(c.get('candidate_pdf_pages')==[1,2,3] for c in chunks))
        self.assertTrue(all(c['pdf_page_start']==1 and c['pdf_page_end']==3 for c in chunks))
    def test_stale_or_forged_locator_pages_are_rejected(self):
        for pages in ([0],[4],[True],['1']):
            with self.subTest(pages=pages),self.assertRaises(ValueError):self.document({'/blocks/0':pages})
    def test_header_text_is_preserved_separately_when_absent_from_pandoc(self):
        result=self.api().preflight_native(docx_fixture(),'docx')
        self.assertTrue(any('页眉条件不可省略' in item['text'] for item in result['extra_text']))
    def test_unsupported_word_objects_pause_instead_of_silent_partial_import(self):
        for extra in ('<w:p><w:object/></w:p>','<w:altChunk/>','<w:p><w:ins/></w:p>'):
            with self.subTest(extra=extra),self.assertRaises(ValueError):self.api().preflight_native(docx_fixture(extra),'docx')
    def test_unresolved_markdown_asset_pauses_without_host_or_network_lookup(self):
        ast=ast_fixture();ast['blocks'].append({'t':'Para','c':[{'t':'Image','c':[['',[],[]],[],['../../private.png','']]}]})
        with self.assertRaises(ValueError):self.api().normalize_native(ast,source_kind='md',book_id='x',title='x',page_count=1,
            page_candidates={},original_path='source/source.md',pdf_path='source/view.pdf',ast_path='parsed/native/ast.json',
            markdown_path='parsed/native/native.md',image_paths={})
    def test_raw_content_requires_explicit_supported_policy(self):
        ast=ast_fixture();ast['blocks'].append({'t':'RawBlock','c':['html','<img src="https://example.invalid/x">']})
        with self.assertRaises(ValueError):self.api().native_atoms(ast)
    def test_title_moved_into_pandoc_metadata_remains_indexable(self):
        ast=ast_fixture();ast['meta']['title']={'t':'MetaInlines','c':[{'t':'Str','c':'原文标题必须保留'}]}
        self.assertTrue(any(r['text']=='原文标题必须保留' for r in self.api().native_atoms(ast)))
    def test_original_word_coverage_uses_native_records_including_ast_root(self):
        ast={'pandoc-api-version':[1,23,1,2],'meta':{},'blocks':[
            {'t':'Para','c':[{'t':'Str','c':'原生测试'},{'t':'Math','c':[{'t':'InlineMath'},'u']}]}]}
        checked=self.api().validate_original_ast(docx_fixture(),'docx',ast)
        self.assertEqual(checked['original_math_count'],1)
    def test_docx_symlink_member_is_not_handed_to_a_converter(self):
        stream=io.BytesIO(docx_fixture())
        with zipfile.ZipFile(stream,'a') as archive:
            item=zipfile.ZipInfo('word/media/link.png');item.create_system=3;item.external_attr=0o120777<<16
            archive.writestr(item,'../../../outside.png')
        with self.assertRaises(ValueError):self.api().preflight_native(stream.getvalue(),'docx')
    def test_inline_math_and_note_holes_keep_ordered_literal_runs(self):
        ast=ast_fixture();ast['blocks']=[{'t':'Para','c':[{'t':'Str','c':'前文'},
            {'t':'Math','c':[{'t':'InlineMath'},'x^2']},{'t':'Str','c':'后文'},
            {'t':'Note','c':[{'t':'Para','c':[{'t':'Str','c':'条件'}]}]},{'t':'Str','c':'结束'}]}]
        text=next(r for r in self.api().native_atoms(ast) if r['kind']=='text')
        self.assertEqual(text.get('segments'),['前文','后文','结束'])
    def test_lost_note_cannot_be_hidden_by_duplicate_body_text(self):
        original=io.BytesIO(docx_fixture('<w:p><w:r><w:t>仅当C成立，不可省略。</w:t></w:r><w:r><w:footnoteReference w:id="1"/></w:r></w:p>'))
        with zipfile.ZipFile(original,'a') as archive:
            archive.writestr('word/footnotes.xml','<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:footnote w:id="1"><w:p><w:r><w:t>仅当C成立，不可省略。</w:t></w:r></w:p></w:footnote></w:footnotes>')
        ast={'pandoc-api-version':[1,23,1,2],'meta':{},'blocks':[{'t':'Para','c':[
            {'t':'Str','c':'原生测试 仅当C成立，不可省略。'},{'t':'Math','c':[{'t':'InlineMath'},'u']}]}]}
        with self.assertRaises(ValueError):self.api().validate_original_ast(original.getvalue(),'docx',ast)
    def test_original_formula_content_not_just_count_must_match(self):
        ast={'pandoc-api-version':[1,23,1,2],'meta':{},'blocks':[{'t':'Para','c':[
            {'t':'Str','c':'原生测试'},{'t':'Math','c':[{'t':'InlineMath'},'WRONG_FORMULA']}]}]}
        with self.assertRaises(ValueError):self.api().validate_original_ast(docx_fixture(),'docx',ast)
    def test_original_table_cannot_be_flattened_to_unstructured_text(self):
        original=docx_fixture('<w:tbl><w:tr><w:tc><w:p><w:r><w:t>A</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>12</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
        ast={'pandoc-api-version':[1,23,1,2],'meta':{},'blocks':[{'t':'Para','c':[
            {'t':'Str','c':'原生测试 A 12'},{'t':'Math','c':[{'t':'InlineMath'},'u']}]}]}
        with self.assertRaises(ValueError):self.api().validate_original_ast(original,'docx',ast)
    def test_original_referenced_image_cannot_be_omitted_from_ast(self):
        drawing='<w:p><w:r><w:drawing><a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><a:blip xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="rId1"/></a:graphicData></a:graphic></w:drawing></w:r></w:p>'
        stream=io.BytesIO(docx_fixture(drawing))
        from test_ingestion import owned_png
        with zipfile.ZipFile(stream,'a') as archive:
            archive.writestr('word/media/image1.png',owned_png())
            archive.writestr('word/_rels/document.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/></Relationships>')
        ast={'pandoc-api-version':[1,23,1,2],'meta':{},'blocks':[{'t':'Para','c':[
            {'t':'Str','c':'原生测试'},{'t':'Math','c':[{'t':'InlineMath'},'u']}]}]}
        with self.assertRaises(ValueError):self.api().validate_original_ast(stream.getvalue(),'docx',ast)
    def test_fraction_numerator_and_denominator_are_not_interchangeable(self):
        original=docx_fixture('<w:p><m:oMath><m:f><m:num><m:r><m:t>a</m:t></m:r></m:num><m:den><m:r><m:t>b</m:t></m:r></m:den></m:f></m:oMath></w:p>')
        ast={'pandoc-api-version':[1,23,1,2],'meta':{},'blocks':[{'t':'Para','c':[{'t':'Str','c':'原生测试'},
            {'t':'Math','c':[{'t':'InlineMath'},'u']},{'t':'Math','c':[{'t':'InlineMath'},r'\frac{a}{b}']}]}]}
        self.api().validate_original_ast(original,'docx',ast)
        ast['blocks'][0]['c'][2]['c'][1]=r'\frac{b}{a}'
        with self.assertRaises(ValueError):self.api().validate_original_ast(original,'docx',ast)


if __name__=='__main__':unittest.main()
