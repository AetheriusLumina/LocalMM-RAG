"""A table cell must retain its row/column neighbours and source parent."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from localmm_rag.structure import table_units, glossary_context, reference_graph, expand_references


class StructureTests(unittest.TestCase):
    def test_row_and_column_views_preserve_header_value_binding(self):
        chunk={"chunk_id":"parent","captions":["表：符号"],"html":'<table><tr><td>种类</td><td>标注</td></tr><tr><td>准静止锋</td><td>红蓝双实线</td></tr></table>'}
        units=table_units(chunk)
        self.assertTrue(any('准静止锋' in u['text'] and '红蓝双实线' in u['text'] for u in units))
        self.assertTrue(all(u['parent_id']=='parent' for u in units))

    def test_alternating_label_and_symbol_rows_keep_image_reference(self):
        chunk={"chunk_id":"p","html":'<table><tr><td>参数甲</td><td>参数乙</td></tr><tr><td><img src="a.jpg"/>(红色)</td><td>(蓝色)</td></tr></table>'}
        units=table_units(chunk)
        self.assertTrue(any('参数甲' in u['text'] and '红色' in u['text'] and 'a.jpg' in u['text'] for u in units))

    def test_rowspan_occupies_original_column_without_shifting_next_cell(self):
        chunk={"chunk_id":"p","html":'<table><tr><td rowspan="2">甲</td><td>乙</td></tr><tr><td>丙</td></tr></table>'}
        texts=[u['text'] for u in table_units(chunk)]
        self.assertTrue(any('乙' in t and '丙' in t and '甲' not in t for t in texts))

    def test_glossary_contains_only_retrieved_source_excerpts(self):
        chunks=[{"chunk_id":"c1","semantic_text":"对流有效位能(CAPE)是浮力做功。"},{"chunk_id":"c2","semantic_text":"没有英文术语。"}]
        context=glossary_context(chunks)
        self.assertIn('c1',context)
        self.assertIn('CAPE',context)
        self.assertNotIn('c2',context)

    def test_reference_resolver_uses_real_captions_not_other_mentions(self):
        chunks={'p':{'chunk_id':'p','table_ids':['表8.1'],'captions':[]},
                't':{'chunk_id':'t','table_ids':['表8.1'],'captions':['表 8.1 中尺度符号']},
                'other':{'chunk_id':'other','table_ids':['表8.1'],'captions':[]}}
        ids,edges=expand_references(['p'],chunks,reference_graph(chunks.values()))
        self.assertEqual(ids,['p','t'])
        self.assertEqual(edges,[{'from':'p','reference':'表8.1','to':'t'}])

    def test_missing_reference_does_not_create_a_fictional_target(self):
        chunks={'p':{'chunk_id':'p','table_ids':['表99.9'],'captions':[]}}
        self.assertEqual(expand_references(['p'],chunks,reference_graph(chunks.values())),(['p'],[]))
