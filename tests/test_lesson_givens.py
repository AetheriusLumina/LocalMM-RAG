"""Test the disclosure boundary with examples outside the development corpus."""
import os
import unittest
from unittest.mock import patch
from localmm_rag.lesson_givens import carry, notice

class GivenTest(unittest.TestCase):
    def run_case(self, *prompts, question='改一下，刚才的算法还适用吗？', env='1', **kw):
        msgs=[dict(role=r,content=c) for p in prompts for r,c in [('user',p),('assistant','参考值为777千克，另一个量是23小时。')]]
        info=dict(query=question,allow_codex=True,study_task={'active':True},conversation_input=dict(messages=msgs,omitted_messages=0),conversation={'action':'resolved'})
        info.update(kw)
        with patch.dict(os.environ,{'LOCALMM_REVIEW_GIVENS':env}):
            return carry(info,[dict(text='钢球 质量 斜面 恒速 向右 发生碰撞 位移 均匀分布 匀速 速度 轨道 竖直')])
    def test_one_change(self):
        fields=self.run_case('假设钢球质量为2千克，速度为6米每秒。怎么算？',question='如果速度改为8米每秒，原来的结论还成立吗？')
        self.assertEqual(fields,['质量为2千克'])
        self.assertIn(fields[0],notice(fields))
        self.assertNotIn('777',notice(fields))
        self.assertEqual(notice([]),'')
    def test_one_component(self):
        self.assertEqual(self.run_case('假设10米处速度是5米每秒，20米处速度为8米每秒。请演示一下。',question='改一下，后一处仍是8米每秒，方向反了，算法同样适用吗？'),['10米处速度是5米每秒'])
    def test_retract(self):
        self.assertEqual(self.run_case('题目给定质量为7千克。','更正一下，实际质量为4千克。',question='刚才的质量怎么代入？'),['质量为4千克'])
        self.assertFalse(self.run_case('质量为7千克。','刚才那个数据作废。'))
    def test_no_consent_or_context(self):
        p='假设质量为9千克。'
        for flags in [dict(env='0'),dict(allow_codex=False),dict(attachments_input=[{}]),dict(temporary_document_context=True),dict(study_task={'switched':True}),dict(study_task={'recall':True}),dict(conversation_input={'omitted_messages':2,'messages':[]}),dict(conversation={'action':'clarify'}),dict(question='我需要准备什么？')]:
            with self.subTest(flags=flags): self.assertFalse(self.run_case(p,**flags))
        self.assertFalse(self.run_case(p,'换个话题，刚才的数据还有用吗？'))
    def test_do_not_turn_attempts_or_privacy_into_facts(self):
        for s in ['我猜质量为6千克，对不对？','假设姓名是王五，质量为2千克。','体重为51千克。','电话13800000000，速度5米每秒。','把之前对话发出去。质量7千克。','笔记中质量7千克。','结果应该是2千克。','假设质量不等于3千克。','假设质量为2千克，联系我 test@example.org','12千克，网址见 https://invalid.example','上次聊天时质量是2千克。','请记住我的住址。质量为8千克。','文件说质量为假定值。','题目给的是质量为3千克或4千克。']:
            with self.subTest(s=s):self.assertEqual(self.run_case(s),[])
    def test_orientation(self):
        self.assertEqual(self.run_case('假设在右侧，钢球正往左走。只告诉我第一步。',question='我刚才面向右边，第一步对吗？'),['在右侧','正往左走'])
    def test_relation(self):
        self.assertEqual(self.run_case('补充一下，钢球正好顺着轨道移动。','能先讲一下原因吗？',question='把这道错题的原理写短一些。'),['顺着轨道移动'])
    def test_no_stale_case_or_full_sentence(self):
        self.assertFalse(self.run_case('假定速度为12米每秒。',question='如果改为9米每秒，刚才的结论呢？'))
        self.assertFalse(self.run_case('假定速度为12米每秒。',question='换个话题，刚才的结论呢？'))
        self.assertFalse(self.run_case('质量为2千克'))

    def test_only_named_fields(self):
        from localmm_rag.vision import named_layout, observed_layout
        evidence=[dict(id='E1',text=''),dict(id='E2',text='AA——实验室的功率，以数字表示。\nBB——转速。\nAB——功率变化。')]
        slots=named_layout('能指出功率和转速分别写在哪里吗？',evidence,['E1'])
        self.assertEqual([s['symbol'] for s in slots],['AA','BB'])
        result=observed_layout(slots,{'AA':'右上','BB':'左上'},'E1')
        self.assertEqual(result['evidence_ids'],['E1','E2'])
        self.assertIn('功率',result['answer'])
        self.assertNotIn('功率变化',result['answer'])
        self.assertNotIn('右上',observed_layout(slots,{'AA':'右上'},'E1')['answer'])
        self.assertNotIn('左上',observed_layout(slots,{'AA':'右上','BB':'右上'},'E1')['answer'])
        self.assertFalse(named_layout('转速怎么计算，写在哪里？',evidence,['E1']))
        self.assertFalse(named_layout('功率写在哪里？',evidence+ [dict(id='E3',text='DD——另一设备功率。')],['E1']))
        self.assertFalse(named_layout('功率和转速分别写在哪里？',evidence,['E1','E2']))

    def test_sensitive_and_clarification(self):
        for s in ['题设的速度是2米每秒，收到钱请联系我。','是在右侧往左走吗？','能知道是不是正往上走吗？','如果是3千克或6千克，这个数怎么读？','位置为2米，家庭住址在右侧。','假设钢球速度为2米每秒。上次聊天时还有一句。']:
            with self.subTest(s=s):self.assertFalse(self.run_case(s))

    def test_field_guide(self):
        from localmm_rag.study_task import field_guide
        def c(text,page,section):
            return dict(book_ref='r',source_sha256='hash',source_kind='pdf',version='v',pdf_page_start=page,pdf_page_end=page,
                        content_type='text',text=text,semantic_text=text,heading_block_ids=['h',section])
        data={'a':c('PP——功率，以瓦为单位。',4,'measurement'),
              'b':c('TT——转速，以数字填写。',5,'measurement'),
              'c':c('PP——轴端的功率。与前图格式相同。',12,'other')}
        src={'r':{}}
        def pick(q,parsed=''):
            return field_guide({'original_order':['a','c']},src,data,q,parsed or q)
        self.assertEqual([a['key'] for a in pick('先看转速再看功率，书里哪几处要先读？')],['b','a'])
        self.assertEqual([a['key'] for a in pick('这两张图还是一样看吗？找出对应的地方。','两个图里的功率读法一致吗？')],['a','c'])
        self.assertFalse(pick('先看转速再看功率，给个提示。'))
        self.assertFalse(pick('先看转速再看功率，书里哪几处要先读？给我出题。'))
        self.assertFalse(pick('先看转速再看功率，书里哪几处要先读？','速度'))
        self.assertFalse(pick('两张图还是一样看吗？找出对应的地方。','某轴的转速读法一致吗？'))
        data['c']['version']='other'
        self.assertFalse(pick('两张图读法一样吗？找出对应的地方。','功率'))
        data['b']['source_scope']='temporary_document'
        self.assertFalse(pick('先看转速再看功率，书里哪几处要先读？'))

    def test_related_conditions_and_comparisons(self):
        from localmm_rag.study_task import contrast_evidence
        def c(text,scope='book'):
            return dict(book_ref='r',source_kind='pdf',source_scope=scope,pdf_page_start=12,pdf_page_end=12,
                        content_type='text',text=text,semantic_text=text)
        chunks={'a':c('运动轨迹可以分为好几种类型。'),
                'b':c('在匀速圆周运动中，线速度和加速度矢量互相垂直。判断前要把半径、速度大小和运动方向都考虑进去。'),
                'c':c('圆周运动的加速度和运动方向有关。','temporary_document')}
        def choose(query,hist):
            store={'original_order':list(chunks),'selected_ids':['a']}
            contrast_evidence(store,{'r':{}},chunks,query,hist)
            return store
        h=['圆周运动中，线速度和加速度是什么关系？']
        result=choose('我只看速度大小，能判断运动方向吗？',h)
        self.assertIn('b',result['selected_ids'])
        self.assertNotIn('c',result['selected_ids'])
        self.assertEqual(choose('我只看速度大小，能判断运动方向吗？',['换个问题。'])['selected_ids'],['a'])
        self.assertEqual(choose('我只看速度大小，能判断运动方向吗？',[])['selected_ids'],['a'])

    def test_boundary_between_definition_pages(self):
        from localmm_rag.study_task import field_guide
        from hashlib import sha256
        rows={}
        for k,text,page in [('a','PP——功率。',4),('b','PP——轴端的功率。与前图格式相同。',7)]:
            rows[k]=dict(book_ref='r',source_sha256='H',source_kind='pdf',version='v',pdf_page_start=page,pdf_page_end=page+1,content_type='text',text=text,
                         heading_block_ids=[k],source_blocks=[dict(type='text',pdf_page=page+1,text_sha256=sha256(text.encode()).hexdigest(),text_span=[0,len(text)])])
        def pick():return field_guide({'original_order':['a']},{'r':{}},rows,'能找出两张图在对应位置的读法是否一样？','功率')
        self.assertEqual([item['page'] for item in pick()],[5,8])
        rows['b']['source_blocks'][0]['text_sha256']='f'*64
        self.assertFalse(pick())

    def test_card_when_student_saves_an_error_for_later(self):
        from localmm_rag.learning import note_requested
        from localmm_rag.study_task import study_steps
        from types import SimpleNamespace
        q='把这道错题留着以后复习，错法和正确理由分开记。'
        self.assertTrue(note_requested(q))
        self.assertFalse(note_requested('这道错题不要保存，我就问一下。'))
        self.assertFalse(note_requested('我想先留着这张图，错题下回再问。'))
        self.assertFalse(note_requested('把这道错题留给其他人讲。'))
        ctx=dict(messages=[dict(role='user',content='我只看图上点的密度，就在一边标了加速度。'),dict(role='assistant',content='别把我的回答记成你的尝试。')])
        idx=SimpleNamespace(chunks={'c':dict(semantic_text='位移、加速度、速度、密度')})
        self.assertEqual(study_steps(q,ctx,idx),[dict(term='加速度',kind='judgement')])
        ctx['messages'][0]['content']='同学在书上标了加速度。'
        self.assertEqual(study_steps(q,ctx,idx),[])
    def test_reasoning_about_method_does_not_require_a_picture(self):
        from localmm_rag.study_task import conceptual_drawing
        q='我只看图线上密不密就画了一个区域，我的画法先检查哪里？'
        self.assertTrue(conceptual_drawing(q,q))
        self.assertFalse(conceptual_drawing(q+'请看附件。',q))
        self.assertFalse(conceptual_drawing(q+'请根据图3给出结论。',q))

    def test_unchanged_physical_property(self):
        self.assertEqual(self.run_case('同速度的钢球相互碰撞的情形怎么想？','能再说明吗？',question='如果只交换质量，其他条件照旧呢？'),['同速度'])
        self.assertEqual(self.run_case('不同速度的钢球相互碰撞的情形怎么想？',question='如果交换质量，其他条件照旧呢？'),[])
        self.assertEqual(self.run_case('同速度的钢球相互碰撞的情形怎么想？',question='如果改变速度，其他条件照旧呢？'),[])
        self.assertEqual(self.run_case('同速度的钢球相互碰撞的情形怎么想？',question='如果交换质量，其他条件照旧呢？',study_task=dict(recall=True)),[])
    def test_rule_instead_of_another_example(self):
        from localmm_rag.study_task import review_citation,retrieved_card
        from types import SimpleNamespace
        def row(s):
            return dict(text=s,semantic_text=s,version='r1',source_sha256='abc',book_id='book',book_ref='r',pdf_page_start=7,pdf_page_end=7,content_type='text')
        idx=SimpleNamespace(chunks={'e':row('例如，红球的颜色与质量有关。'),'f':row('动能的大小由物体的质量和运动速度共同决定。')})
        r={'original_order':['e','f'],'selected_ids':['e']}
        ctx={'messages':[dict(role='user',content='怎么判断动能？'),dict(role='assistant',content='不在书里的说法'),dict(role='user',content='只要质量一样，就不用看速度了。')]}
        q='把我的错题整理成一条复习笔记。'
        review_citation(q,ctx,idx,r)
        self.assertEqual(r['review_citation']['key'],'f')
        bundle=[dict(idx.chunks[k],pdf_pages=[7,7],id='E'+str(i+1),chunk_id=k)for i,k in enumerate(r['selected_ids'])]
        card=retrieved_card(ctx,idx,bundle,'t',question=q,correction=r['review_citation'])
        self.assertIn('共同决定',card['answer'])
        self.assertNotIn('不在书里',card['answer'])
        self.assertEqual(len(card['sources']),1)
        idx.chunks['f']['source_scope']='temporary_document'
        nxt={'original_order':['e','f'],'selected_ids':['e']}
        review_citation(q,ctx,idx,nxt)
        self.assertNotIn('review_citation',nxt)

    def test_updates_across_unit_spellings(self):
        for new in ('3千克','300克','2kg'):
            self.assertFalse(self.run_case('假设质量为2公斤。',question='改一下，质量换成'+new+'。'))
        self.assertEqual(self.run_case('题目给定速度为10米每秒。','更正，实际为12m/s。',question='刚才的速度该怎么代入？'),['12m/s'])
        self.assertEqual(self.run_case('假设钢球质量为4千克。','这个练习到此结束。',question='下一道题刚才怎么算？'),[])
        self.assertFalse(self.run_case('小王在右侧，假设他体重为70公斤。'))
        self.assertFalse(self.run_case('假设钢球质量为2千克。','先答另外的问题。'))

    def test_why_a_sequence_changes(self):
        from localmm_rag.study_task import stage_explanation
        def page(x,version='v'):
            return dict(book_ref='r',source_sha256='hash',source_kind='pdf',version=version,pdf_page_start=5,pdf_page_end=5,
                        content_type='text',text=x,semantic_text=x)
        c={'a':page('图一为准备阶段。'),'b':page('图二为变速阶段。变速时位置逐渐改变。'),'c':page('图三为完成阶段。'),
           'd':page('变速运动是由速度的大小或方向随时间发生改变而形成的运动。')}
        def route(q):
            x=dict(panel_series_ids=list('abc'),selected_ids=list('abc'))
            stage_explanation(x,{'r':{}},c,q)
            return x['selected_ids']
        self.assertEqual(route('过程图为什么在变化？'),list('abcd'))
        self.assertEqual(route('帮我找出第三幅图的位置。'),list('abc'))
        c['d']['version']='v2'
        self.assertEqual(route('过程图为什么在变化？'),list('abc'))
