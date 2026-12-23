"""Navigation clues must keep real source pages and bounded route diversity."""
from pathlib import Path
import hashlib
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.navigation import NavigationIndex


def chunk(cid,page,text='普通内容',**extra):
    return {'chunk_id':cid,'book_id':'book','pdf_page_start':page,'pdf_page_end':page,
        'text':text,'semantic_text':text,'source_blocks':[{'block_id':cid+'b','pdf_page':page}],
        'heading_path':[],'captions':[],'image_paths':[],**extra}


class NavigationTests(unittest.TestCase):
    def test_source_block_pages_do_not_invent_pages_inside_a_chunk_span(self):
        row=chunk('span',2,pdf_page_end=5,source_blocks=[{'block_id':'a','pdf_page':2},{'block_id':'b','pdf_page':5}])
        index=NavigationIndex([row])
        self.assertEqual(sorted(index.pages),[('book',2),('book',5)])

    def test_invalid_source_page_and_duplicate_chunk_ids_fail_closed(self):
        for rows in [[chunk('a',2,source_blocks=[{'pdf_page':9}])],[chunk('a',0)],[chunk('a',2),chunk('a',3)]]:
            with self.assertRaises(ValueError):NavigationIndex(rows)

    def test_catalog_finds_table_labels_not_only_body_ocr(self):
        rows=[chunk('t',7,text='',content_type='table',captions=['表1.2 分析符号'],
                    html='<table><tr><td>CAPE</td><td>红色实线</td></tr></table>'),
              chunk('a',8,heading_path=['温度分析']),chunk('b',9,heading_path=['气压分析'])]
        packet=NavigationIndex(rows).build_packet('CAPE',{},[],limit=3)
        self.assertEqual(packet['cards'][0]['pdf_page'],7)
        self.assertIn('CAPE',packet['cards'][0]['excerpt']['text'])
        self.assertTrue(packet['navigation_only'])
        self.assertFalse(packet['cards'][0]['visually_read'])

    def test_caption_reference_can_recover_a_target_absent_from_original_routes(self):
        rows=[chunk('p',3,'请参见表1.2',table_ids=['表1.2']),
              chunk('t',20,content_type='table',captions=['表1.2 符号'],image_paths=['t.png'])]
        packet=NavigationIndex(rows).build_packet('符号',{},['p'],limit=2)
        target=next(c for c in packet['cards'] if c['pdf_page']==20)
        self.assertTrue(any(r['route']=='reference' and r['reference']=='表1.2' for r in target['reasons']))
        self.assertEqual(target['id'],'P01')

    def test_route_round_robin_deduplicates_pages_without_mixing_scores(self):
        rows=[chunk('a',1),chunk('a2',1),chunk('b',2),chunk('c',3),chunk('d',4)]
        routes={'dense':[{'chunk_id':'a','score':.8},{'chunk_id':'a2','score':.7},{'chunk_id':'b','score':.6}],
                'bm25':[{'chunk_id':'c','score':99.},{'chunk_id':'d','score':50.}]}
        packet=NavigationIndex(rows).build_packet('未知术语',routes,[],limit=3)
        self.assertEqual([c['pdf_page'] for c in packet['cards']],[1,3,2])
        self.assertFalse(any('combined_score' in c for c in packet['cards']))

    def test_zero_lexical_scores_missing_refs_and_unknown_ids_cannot_fabricate_clues(self):
        index=NavigationIndex([chunk('a',1,table_ids=['表99.9'])])
        packet=index.build_packet('不存在',{'bm25':[{'chunk_id':'a','score':0}]},[],limit=3)
        self.assertEqual(packet['cards'],[])
        with self.assertRaises(ValueError):index.build_packet('问题',{},['missing'])
        with self.assertRaises(ValueError):index.build_packet('问题',{'dense':[{'chunk_id':'missing','score':.5}]},[])

    def test_books_with_identical_page_numbers_remain_distinct(self):
        index=NavigationIndex([chunk('a',1),chunk('b',1,book_id='another')])
        packet=index.build_packet('问题',{},['a','b'],limit=2)
        self.assertEqual([(c['book_id'],c['pdf_page']) for c in packet['cards']],[('book',1),('another',1)])

    def test_excerpts_have_reproducible_offsets_and_unknown_printed_pages_stay_unknown(self):
        row=chunk('a',4,'背景文字。目标术语在这里。'+'正文'*400)
        packet=NavigationIndex([row]).build_packet('目标术语',{},['a'],limit=1)
        card=packet['cards'][0];excerpt=card['excerpt']
        self.assertLessEqual(len(excerpt['text']),260)
        self.assertEqual(excerpt['text'],row['semantic_text'][excerpt['start']:excerpt['end']])
        self.assertIsNone(card['printed_page'])
        self.assertEqual(excerpt['pdf_span'],[4,4])
        self.assertNotIn('answer',packet)

    def test_budget_query_and_nonfinite_scores_are_rejected(self):
        index=NavigationIndex([chunk('a',1)])
        for limit in [0,9]:
            with self.assertRaises(ValueError):index.build_packet('问题',{},[],limit=limit)
        with self.assertRaises(ValueError):index.build_packet('',{},[])
        with self.assertRaises(ValueError):index.build_packet('问题',{'dense':[{'chunk_id':'a','score':float('nan')}]},[])

    def test_ablation_flags_disable_added_routes_without_changing_default(self):
        rows=[chunk('p',3,'请参见表1.2',table_ids=['表1.2']),
              chunk('t',20,content_type='table',captions=['表1.2 符号'])]
        index=NavigationIndex(rows)
        packet=index.build_packet('符号',{},['p'],use_catalog=False,use_references=False)
        self.assertEqual([c['pdf_page'] for c in packet['cards']],[3])
        self.assertIn(20,[c['pdf_page'] for c in index.build_packet('符号',{},['p'])['cards']])

    def test_single_page_catalog_does_not_lose_an_exact_match_to_negative_idf(self):
        packet=NavigationIndex([chunk('one',1,captions=['雷暴'])]).build_packet('雷暴',{},[])
        self.assertEqual([c['pdf_page'] for c in packet['cards']],[1])

    def test_cross_page_excerpt_uses_only_hash_verified_blocks_on_that_page(self):
        first,second='第一页的背景。','第二页目标术语。'
        blocks=[{'block_id':'b1','pdf_page':1,'text_span':[0,len(first)],'text_sha256':hashlib.sha256(first.encode()).hexdigest()},
                {'block_id':'b2','pdf_page':2,'text_span':[0,len(second)],'text_sha256':hashlib.sha256(second.encode()).hexdigest()}]
        row=chunk('span',1,pdf_page_end=2,text=first+'\n\n'+second,
                  semantic_text=first+'\n\n'+second,source_blocks=blocks)
        packet=NavigationIndex([row]).build_packet('目标术语',{},['span'])
        self.assertEqual([c['excerpt']['text'] for c in packet['cards']],[first,second])
        self.assertEqual([c['excerpt']['source_pages'] for c in packet['cards']],[[1],[2]])

    def test_unverifiable_cross_page_body_is_not_attributed_to_a_single_page(self):
        row=chunk('span',1,pdf_page_end=2,semantic_text='无法绑定页的整块文字',
                  source_blocks=[{'pdf_page':1},{'pdf_page':2}])
        packet=NavigationIndex([row]).build_packet('文字',{},['span'])
        self.assertTrue(all(c['excerpt']['text']=='' for c in packet['cards']))
        self.assertTrue(all(c['excerpt']['source_pages']==[] for c in packet['cards']))

    def test_compact_card_keeps_one_reason_per_route_and_full_reasons_in_audit(self):
        rows=[chunk(f'c{i}',1) for i in range(12)]
        routes={'dense':[{'chunk_id':f'c{i}','score':1-i/20} for i in range(12)]}
        packet=NavigationIndex(rows).build_packet('问题',routes,[])
        self.assertEqual(len(packet['cards'][0]['reasons']),1)
        self.assertEqual(len(packet['audit']['selected_page_source_reasons'][0]['reasons']),12)
