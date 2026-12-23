"""Richer rescue clues must preserve candidates, existing evidence and provenance."""
from pathlib import Path
import copy
import json
import sys
import unittest
import jieba

# Standalone test invocation must also keep the tokenizer cache in the project.
cache=Path.cwd()/'workspace/cache/retrieval/jieba';cache.mkdir(parents=True,exist_ok=True)
jieba.dt.tmp_dir=str(cache)

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.navigation import NavigationIndex
from localmm_rag.rescue import build_rescue_context,public_navigation,selection_schema,validate_selection,append_page_evidence,selection_deadline


def source(cid,page,text,**extra):
    return {'chunk_id':cid,'book_id':'book','book_title':'例子教材','pdf_page_start':page,'pdf_page_end':page,
        'text':text,'semantic_text':text,'heading_path':['教材','知识分类'],
        'source_blocks':[{'block_id':cid+'b','pdf_page':page}],**extra}


class RescueTests(unittest.TestCase):
    def test_candidates_outside_primary_eight_remain_available_for_selection(self):
        rows=[source(f'c{i}',i+1,'气压编码。') for i in range(15)]
        routes={'dense':[{'chunk_id':c['chunk_id'],'score':1-i/20} for i,c in enumerate(rows)]}
        context=build_rescue_context(NavigationIndex(rows),'气压',routes,['c0'])
        self.assertEqual(len(context['primary_ids']),8)
        self.assertEqual(len(context['candidates']),15)
        self.assertIn(15,[c['pdf_page'] for c in context['candidates']])
        self.assertTrue(all(not c['visually_read'] for c in context['candidates']))

    def test_global_title_match_does_not_expand_a_query_to_every_page(self):
        rows=[source(f'c{i}',i+1,'正文',heading_path=['气象教材','独立章节'+str(i)]) for i in range(20)]
        context=build_rescue_context(NavigationIndex(rows),'气象教材',{},[])
        self.assertEqual(context['candidates'],[])
        self.assertTrue(context['chapter_outline'])

    def test_even_nonpositive_supplied_bm25_candidates_are_preserved_as_weak_clues(self):
        index=NavigationIndex([source('a',1,'甲'),source('b',2,'乙')])
        context=build_rescue_context(index,'未知',{'dense':[{'chunk_id':'a','score':.8}],
            'bm25':[{'chunk_id':'b','score':0}]},[])
        self.assertEqual({c['pdf_page'] for c in context['candidates']},{1,2})

    def test_neighbouring_graphics_are_navigation_only_and_stay_within_the_source(self):
        idx=NavigationIndex([
            source('a',9,'具体构造见图 4.3。'),
            source('b',10,'',content_type='image',image_paths=['sample']),
            source('c',11,'',content_type='image',image_paths=['other']),
            source('d',8,'',content_type='image',heading_path=['别的章节'],image_paths=['other']),
            source('g',10,'',book_id='second',content_type='image',image_paths=['different']),
        ])
        ctx=build_rescue_context(idx,'结构标注怎么看？',{},['a'])
        self.assertEqual([(c['book_id'],c['pdf_page']) for c in ctx['candidates']],[('book',9),('book',10)])
        new=ctx['candidates'][-1]
        self.assertIn('visual_neighbour_of_9',new['routes'])
        self.assertFalse(new['visually_read'])
        self.assertNotIn('sample',json.dumps(public_navigation(ctx)))
        self.assertEqual(ctx['candidates'][0]['id'],'P01')
        self.assertNotIn(new['id'],ctx['primary_ids'])

    def test_no_visual_expansion_without_numbered_reference_or_exact_page(self):
        for text,locator in [('内容随附图说明。','pdf'),('详见表 3。','rendered_pdf_candidates')]:
            idx=NavigationIndex([source('a',9,text,locator_kind=locator,candidate_pdf_pages=[9]),
                                 source('b',10,'',content_type='table',image_paths=['table'])])
            ctx=build_rescue_context(idx,'案例',{},['a'])
            self.assertEqual([c['pdf_page'] for c in ctx['candidates']],[9])

    def test_selection_cannot_invent_duplicate_or_over_budget_page_ids(self):
        rows=[source(f'c{i}',i+1,'说明') for i in range(5)]
        context=build_rescue_context(NavigationIndex(rows),'说明',{},[c['chunk_id'] for c in rows])
        base={'clue_ids':['P01'],'reason':'补查完整条件','missing_information':['单位'],'needs_clarification':False}
        self.assertEqual(validate_selection(base,context),[('book',1)])
        for ids in [['P99'],['P01','P01'],['P01','P02','P03','P04']]:
            with self.assertRaises(ValueError):validate_selection(base|{'clue_ids':ids},context)
        self.assertEqual(validate_selection(base|{'clue_ids':[]},context),[])
        self.assertNotIn('P99',json.dumps(selection_schema(context)))

    def test_selected_page_text_is_appended_without_clipping_or_replacing_old_evidence(self):
        index=NavigationIndex([source('a',1,'原始资料'),source('b',2,'新页文字'*300)])
        original=[{'id':'E1','chunk_id':'a','text':'已有全文'*800,'pdf_pages':[1,1],'content_type':'text'}]
        before=copy.deepcopy(original)
        updated=append_page_evidence(original,index,[('book',2)])
        self.assertEqual(original,before);self.assertEqual(updated[0],before[0])
        self.assertEqual(updated[1]['id'],'E2')
        self.assertIn('新页文字'*300,updated[1]['text'])
        self.assertEqual(updated[1]['pdf_pages'],[2,2])
        self.assertEqual(updated[1]['source_chunk_ids'],['b'])

    def test_selection_reserves_final_answer_time_within_shared_deadline(self):
        self.assertEqual(selection_deadline(200,100),140)
        self.assertEqual(selection_deadline(400,100),160)
        self.assertEqual(selection_deadline(520,100),175)
        for remaining in range(85,500):
            selected=selection_deadline(remaining,0)
            self.assertLessEqual(selected+45,remaining)
            self.assertLessEqual(selected,75)
        self.assertIsNone(selection_deadline(170,100))
        self.assertLessEqual(selection_deadline(190,100),145)

    def test_shared_metadata_encoding_preserves_every_candidate_and_outline_item(self):
        index=NavigationIndex([source('a',1,'第一段'),source('b',2,'第二段')])
        context=build_rescue_context(index,'说明',{},['a','b'])
        encoded=public_navigation(context)
        self.assertEqual([c['id'] for c in encoded['candidates']],['P01','P02'])
        self.assertEqual(encoded['documents'][encoded['candidates'][1]['document']], 'book')
        self.assertEqual([encoded['heading_texts'][i] for i in encoded['candidates'][1]['chapter']],['教材','知识分类'])
        self.assertEqual(len(encoded['chapter_outline']),len(context['chapter_outline']))
