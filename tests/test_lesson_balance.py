import unittest
from types import SimpleNamespace

from localmm_rag import source_review,study_task

def chunk(key,ref,body,page=1):
    return dict(chunk_id=key,book_ref=ref,book_id=ref,source_sha256=ref*64,version='v1',book_title='text',
                original_chunk_id=key,content_type='text',pdf_page_start=page,pdf_page_end=page,
                semantic_text=body,heading_block_ids=[ref,'h1'])

class BalancedEvidence(unittest.TestCase):
    def test_each_source_gets_an_equal_search_window_not_a_guaranteed_quote(self):
        chunks={str(i):chunk(str(i),'a' if i<7 else 'b','不同电阻的选择依据。') for i in range(14)}
        chunks['none']=chunk('none','x','范围外。')
        scope=dict(original_order=['none']+list(chunks))
        idx=SimpleNamespace(chunks=chunks)
        seen=[dict(book_ref='a',chunk_id='0'),dict(book_ref='b',chunk_id='7')]
        rows=source_review._ranked_reserves(seen,idx,scope,depth=3)
        self.assertEqual([r['chunk_id'] for r in rows],['1','2','8','9'])
        self.assertNotIn('none',[r['chunk_id'] for r in rows])

    def test_same_section_supplies_a_premise_and_only_from_the_active_edition(self):
        before=chunk('k','a','补充说明。\n\n当电阻与电感都可忽略时，才可以按照理想电路处理。')
        cur=chunk('l','a','在上述条件下，电阻与电感的影响可忽略。',2)
        idx=SimpleNamespace(chunks={'k':before,'l':cur})
        records=source_review.evidence_bundle([cur])
        state=dict(original_order=['l','k'])
        hook=source_review.related_premises
        actual=hook(records,idx,state)
        self.assertEqual([e['chunk_id'] for e,_ in actual],['k'])
        e,(start,end)=actual[0]
        self.assertEqual(e['text'][start:end],before['semantic_text'].split('\n\n')[1])
        for kw in [dict(book_ref='b'),dict(version='v2'),dict(source_scope='temporary_document'),
                   dict(heading_block_ids=['a','different']),dict(pdf_page_end=7),dict(source_sha256='x')]:
            idx.chunks['k']=dict(before,**kw)
            self.assertEqual(hook(records,idx,state),[])
        idx.chunks['k']=before
        self.assertEqual(hook(records,idx,dict(original_order=['l'])),[])

    def test_explaining_a_legend_is_separate_from_reading_the_plot(self):
        label='S——扭矩，以刻线表示。一格表示3 Nm，未测时标星。'
        row=dict(id='E1',text=label,chunk_id='label',pdf_pages=[5,5],book_ref='a')
        q='扭矩图例的刻线应该怎么看？'
        result=study_task.legend_excerpt(q,[row])
        self.assertEqual(result['quote'],label)
        self.assertEqual(result['id'],'E1')
        self.assertIsNone(study_task.legend_excerpt(q+'为什么？',[row]))
        self.assertIsNone(study_task.legend_excerpt(q+'请对照我的截图。',[row]))
        self.assertIsNone(study_task.legend_excerpt(q,[dict(row,text=label+'[点击](bad)')]))

    def test_ambiguous_candidate_page_is_not_offered(self):
        base=chunk('l','a','功率符号说明。',6)
        fig=dict(chunk('f','a','',4),image_paths=['x'],content_type='image')
        lookup=study_task.nearby_illustration
        self.assertEqual(lookup(base,{'f':fig}),'f')
        self.assertIsNone(lookup(base,{'f':fig,'g':dict(fig,chunk_id='g',pdf_page_start=5,pdf_page_end=5)}))
        self.assertIsNone(lookup(base,{'f':dict(fig,version='v2')}))
        self.assertIsNone(lookup(base,{'f':dict(fig,heading_block_ids=['a','h2'])}))

class ScopedTable(unittest.TestCase):
    def setUp(self):
        from localmm_rag.range_table import guided_lookup
        self.find=guided_lookup
        self.table=dict(book_ref='a',id='E4',source_kind='pdf',content_type='table',pdf_pages=[7,7],
                        text='等级\n时段磨损量(mm)\n\n2 h 磨损量\n8 h 磨损量\n\n轻度\n<1\n<3\n\n中度\n1~3\n3~4\n\n重度\n>3\n>4')
        self.q='这个数是2小时累计的，表格里怎么查？'
        self.initial='平均磨损量为3毫米，怎么查等级？'
        self.history=['磨损量是3毫米，怎么查等级？']

    def test_same_value_new_column_and_boundary(self):
        res=self.find(self.q,self.history,[self.table])
        self.assertIn('中度',res['body'])
        q='写错了，实际是8小时，结论要改吗？'
        res=self.find(q,self.history+[self.q],[self.table])
        self.assertIn('8 h',res['body'])
        self.assertIn('2 h',res['body'])
        self.assertEqual(res['body'].count('中度'),2)
        self.assertIsNone(self.find(q,[self.q],[self.table]))

    def test_refuse_outside_scope_and_unsafe_headers(self):
        for c in [dict(source_scope='temporary_document'),dict(content_type='text'),
                  dict(source_kind='docx'),dict(pdf_pages=[7,8]),dict(book_ref=None)]:
            self.assertIsNone(self.find(self.q,self.history,[dict(self.table,**c)]))
        for a,b in [('磨损量','磨损量[点]'),('1~3','3~1'),('>3','≥3'),('mm','cm'),('1~3','1~2')]:
            table=dict(self.table,text=self.table['text'].replace(a,b))
            self.assertIsNone(self.find(self.q,self.history,[table]))
        for s in ['3至5毫米','3毫米和4毫米','-3毫米','3厘米','3毫米/小时','-13毫米','3.01米']:
            self.assertIsNone(self.find(self.q,['磨损量为'+s+'，怎么查等级？'],[self.table]))
        for extra in ['不要说答案','再解释原因','顺便看看图','只提示','帮我出个题','但我改成了4毫米']:
            self.assertIsNone(self.find(self.q+extra,self.history,[self.table]))
        self.assertIsNone(self.find(self.q,self.history,[self.table,dict(self.table,id='E6',book_ref='b')]))
