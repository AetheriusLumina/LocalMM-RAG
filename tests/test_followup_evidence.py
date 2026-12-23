"""Recover an unchanged condition and the original definition locally."""
import json
from unittest import TestCase
from localmm_rag import source_review as sr,lesson_givens

class FollowupEvidence(TestCase):
    def test_reordering_a_pair_relocates_the_cited_formula(self):
        q='把左右的刻度交换一下，其余条件不变。'
        formula=r'F=k\frac{a-b}{L}'
        line='已知角度固定时，弹簧拉力可用 $'+formula+'$ 表示，长度单位应统一。'
        e=dict(chunk_id='s',book_ref='x',source_kind='pdf',content_type='text',text=line,version='v1')
        ctx=dict(omitted_messages=0,messages=[
            dict(role='user',content='用同长度的弹簧拉力怎么计算？'),
            dict(role='assistant',content=r'弹簧拉力用 \('+formula+r'\) 计算。[E2]'),
            dict(role='user',content='要把刻度直接加起来吗？'),
            dict(role='assistant',content='应先确认定义。[E1]')])
        def get(question=q,rows=None,**kw):
            return sr.restated_example(question,dict(ctx,**kw),rows or [e])
        self.assertEqual(get(),{'s':[[0,len(line)]]})
        self.assertFalse(get(omitted_messages=2))
        self.assertFalse(get(rows=[dict(e,source_scope='temporary_document')]))
        self.assertFalse(get(rows=[dict(e,text=line.replace('a-b','b-a'))]))
        self.assertFalse(get(rows=[e,dict(e,chunk_id='t',book_ref='y')]))
        self.assertFalse(get(question='换道题，改一下左右刻度。'))
        for reset in ('换道题','撤回上个例子','下一题','重来'):
            self.assertFalse(get(question=reset+'，'+q))
            self.assertFalse(get(messages=ctx['messages']+[dict(role='user',content=reset)]))

    def test_carry_only_explicit_invariant_into_immediate_missing_data_check(self):
        q='这次还缺哪些量，能不能计算？'
        ev=[dict(text='用长度和宽度可以求出面积。')]
        prior=['想看同长度的纸条。','把两条的宽度换一下，其他条件不变。']
        self.assertEqual(lesson_givens.extract(q,prior,ev),['同长度'])
        self.assertFalse(lesson_givens.extract(q,prior+['改成不同长度。'],ev))
        self.assertFalse(lesson_givens.extract(q,prior+['换个话题。'],ev))
        self.assertFalse(lesson_givens.extract(q,prior,[]))
        self.assertFalse(lesson_givens.extract('这次如何看图？',prior,ev))
        self.assertFalse(lesson_givens.extract(q,['公司要求同长度的纸条。',prior[-1]],ev))

    def test_named_stage_comparison_is_a_rule_not_a_pixel_question(self):
        q='能在同一组图上对比最初和稳定阶段，说说看哪些特征才能分出来吗？'
        ev=[dict(id='E1',book_ref='m',text='最初阶段出现少量晶核，稳定阶段才形成固体。')]
        record=dict(local_material_reason='original_page',local_pages_read=True,
            generation=dict(content=json.dumps(dict(status='answered',claims=[
                dict(text='最初阶段形成固体。',evidence_ids=['E1'])]))))
        def gate(question,**kw):
            return sr.page_review_gate(question,question,dict(record,**kw),ev,authorized=True)
        self.assertTrue((gate(q) or {}).get('review'))
        self.assertFalse(gate(q,attachments_input=[1]))
        self.assertFalse(gate('比较这组图的阶段，左侧有几条线？'))
        self.assertFalse(gate('按原图对比两个阶段，看哪些颜色才能分出？'))
