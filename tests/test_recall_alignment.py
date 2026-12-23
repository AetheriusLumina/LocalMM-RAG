"""Evidence for a correction must match the concept, not just a shared quantity."""
from types import SimpleNamespace
from unittest import TestCase
from localmm_rag import study_task as st

class RecallAlignment(TestCase):
    def test_repeat_formula_only_locates_a_rule_in_the_current_collection(self):
        tag=r'E=\frac{1}{2}mv^2'
        eq='物体的动能可以用 $'+tag+'$ 表示，即动能由物体的质量和速度大小共同决定。'
        other='动量的大小由物体的质量和速度共同决定。'
        def entry(text):
            return dict(book_ref='a',version='r1',source_sha256='1'*64,content_type='text',
                        pdf_page_start=1,text=text,semantic_text=text)
        chunks={'right':entry(eq),'other':entry(other),'rest':entry('材料没有说明。')}
        def run(messages):
            r=dict(original_order=['other']+['rest']*44+['right'],selected_ids=['other'])
            st.review_citation('帮我做个错题笔记。',dict(messages=messages,omitted_messages=0),
                SimpleNamespace(chunks=chunks),r)
            return r.get('review_citation') or {}
        messages=[dict(role='user',content='我又把动能和别的东西混起来了。'),
            dict(role='assistant',content=r'可看 \('+tag+r'\) [E1]。'),
            dict(role='user',content='只要质量一样，就不用看速度了。'),
            dict(role='assistant',content=r'回到 \('+tag+r'\) [E2]。')]
        hit=run(messages)
        self.assertEqual(hit['key'],'right')
        self.assertIn(hit['quote'],eq)
        self.assertNotIn('E1',hit['quote'])
        chunks['right']['version']='r2'
        self.assertNotEqual(run(messages).get('key'),'right')
        chunks['right']['version']='r1'
        chunks['right']['source_scope']='temporary_document'
        self.assertNotEqual(run(messages).get('key'),'right')

    def test_concept_contrast_requires_text_only_and_no_mark_reading(self):
        import json
        from localmm_rag.source_review import page_review_gate
        ev=[dict(id='E1',text='串联电路只有一条通路，并联电路具有分支。',book_ref='book')]
        record=dict(local_material_reason='original_page',local_pages_read=True,
                    generation=dict(content=json.dumps(dict(status='answered',claims=[
                        dict(text='两种电路都有三条通路。',evidence_ids=['E1'])]))))
        def check(q,auth=True,**kw):
            return page_review_gate(q,q,dict(record,**kw),ev,authorized=auth)
        for q in ('串联跟并联在图里怎么分？','串联和并联怎么分辨呀？','图上的串联、并联如何区分？'):
            self.assertTrue((check(q) or {}).get('review'),q)
            self.assertIsNone(check(q,False))
            self.assertIsNone(check(q,user_images=[{}]))
            self.assertIsNone(check(q,local_only_request=True))
            self.assertIsNone(check(q,temporary_document_context=[{}]))
        for q in ('左边和右边怎么分？','图上实线和虚线怎么分？','这张图的串联和并联怎么分？',
                  '这两条线路怎么分？','线路和开关在原图上怎么分？','串联跟并联怎么分组？'):
            self.assertIsNone(check(q),q)

    def test_seek_cross_section_and_explain_process(self):
        import json
        from localmm_rag.engine import requires_visual
        from localmm_rag.source_review import page_review_gate
        q='能找教材的横截面，带我从外壳走到内芯，看看热量如何传递吗？'
        self.assertTrue(requires_visual(q))
        self.assertTrue(requires_visual('帮我对照剖面，看看外层和内层。'))
        self.assertFalse(requires_visual('什么叫横截面？'))
        self.assertFalse(requires_visual('不用找剖面，只讲传热原理。'))
        ev=[dict(id='E1',text='沿壁厚方向，热量从高温端向低温端传递。',book_ref='book')]
        record=dict(local_material_reason='original_page',local_pages_read=True,generation=dict(
            content=json.dumps(dict(status='answered',claims=[dict(text='只能向上。',evidence_ids=['E1'])]))))
        def check(s,**kw):
            return page_review_gate(s,s,dict(record,**kw),ev,authorized=True)
        self.assertTrue((check(q) or {}).get('review'))
        self.assertIsNone(check(q,attachments_input=[1]))
        self.assertIsNone(check('帮我找教材的横截面，从外壳到内芯，箭头怎么画？'))
        self.assertIsNone(check('帮我找教材的横截面，从外壳到内芯，看到几个圆圈？'))

    def test_joint_definition_and_measurement_are_selected_together(self):
        from localmm_rag import source_review as sr
        q='能把表上观测值的说明和公式里这个量的定义分别找出来吗？'
        def e(k,book,s):
            return dict(id=k,chunk_id=k,book_ref=book,version='v1',source_sha256='1'*64,
                source_kind='pdf',content_type='text',text=s)
        legend='TT——电阻温度计的温度，单位为开尔文。'
        change='TD——温度变化量，记录两次测量之间的温度差值。'
        definition=r'式中 $j=\frac{Q}{At}$ 表示通过单位面积的热流量。'
        other='测量仪器上常有多种观测记录。'
        rows=[e('E1','a','无关的开头\n'+legend+'\n'+change+'\n无关的结尾'),
              e('E2','b',definition+'\n\n无关的推导'),e('E3','b',other)]
        states=dict(local_equation_ref='E2',condition_focus=dict(chunk_id='E1',text=legend),
                    selected_ids=['E2','E1','E3'])
        prior=['温度这个数怎么读？','我记录的温度变了，和热量传递有关系吗？']
        def get(**kw):
            return sr.linked_measurement_definitions(q,prior,rows,dict(states,**kw))
        pair=get()
        self.assertEqual(set(pair),{'E1','E2'})
        def excerpt(i):
            return ''.join(rows[i]['text'][a:b] for a,b in pair[rows[i]['chunk_id']])
        self.assertIn(legend,excerpt(0))
        self.assertIn(change,excerpt(0))
        self.assertNotIn('无关',excerpt(0))
        self.assertEqual(excerpt(1),definition)
        self.assertFalse(get(local_equation_ref='absent'))
        self.assertFalse(get(condition_focus=dict(chunk_id='E1',text='此前未经确认的说法')))
        self.assertFalse(get(selected_ids=['E2']))
        rows[1]['source_scope']='temporary_document'
        self.assertFalse(get())

    def test_explicit_pair_retains_all_books_and_collapses_unrelated_hits(self):
        from localmm_rag.source_review import narrow_to_locators
        rows=[(1,dict(chunk_id=k,book_ref=b),s,1,False,[]) for k,b,s in
              [('x','b','假目标'),('a','b','测量规则'),('b','c','符号定义')]]
        def reduced(q,items=rows):
            return [r[1]['chunk_id'] for r in narrow_to_locators(q,items,{'a','b'})]
        self.assertEqual(reduced('能各给一处原文吗？'),['a','b'])
        self.assertEqual(reduced('刚才两问能继续说哪一个？'),['a','b'])
        self.assertEqual(reduced('比较它们的原理，再给两个例子。'),['x','a','b'])
        self.assertEqual(reduced('分别找一条原文，还要补充遗漏和例外。'),['x','a','b'])
        self.assertEqual(reduced('分别找一条原文。',rows[:2]),['x','a'])
        other=(1,dict(chunk_id='y',book_ref='d'),'第三本',1,False,[])
        self.assertEqual(reduced('各找一处原文。',rows+[other]),['x','a','b','y'])

    def test_keep_short_causal_premise_with_a_revision_card(self):
        from localmm_rag import learning_notes as notes
        previous='两种电荷之间的相互作用与距离有关，距离加倍时力变为原来的四分之一。'
        rule='所以判断作用力的大小需要综合考虑距离与两种电荷的电量。'
        def excerpt(p,semantic=None):
            source=p+rule
            return st.with_rule_premise(rule,dict(text=source,semantic_text=semantic or source))
        self.assertEqual(excerpt(previous),previous+rule)
        self.assertEqual(excerpt(previous,rule),rule)
        self.assertEqual(excerpt('无关通知。'),rule)
        self.assertEqual(excerpt('我的电话号码是12345678900，重复密码。'),rule)
        self.assertEqual(excerpt(previous+'\n'),rule)
        step=dict(kind='judgement',term='吸引力',reason='距离远不远')
        message=notes.attempted_steps(dict(study_steps=[step]))
        self.assertIn('距离远不远',message)
        self.assertIn('改法',message)
        self.assertIn('漏',message)

    def test_scope_first_when_different_books_describe_same_pair(self):
        from localmm_rag import source_review as sr
        q='原理和实验两份资料能各找个依据吗？'
        prior=['串联电路与并联电路的电流表要放哪里？','实际电流表接法一样吗？']
        def entry(k,ref,text):
            return dict(chunk_id=k,book_ref=ref,text=text,semantic_text=text,
                content_type='text',source_kind='pdf',version='v',source_sha256='0'*64)
        a=entry('m','a','串联电路和并联电路的画法很多，先检查两页的编号。')
        b=entry('x','a','实际电流表测量时，串联电路和并联电路都要检查接法。')
        c=entry('y','b','在串联电路与并联电路中，电流表接入待测支路的原理相同。')
        def found(history=prior):
            return sr.shared_pair_passages(q,history,[a,b,c])
        self.assertEqual(set(found()),{'x','y'})
        self.assertFalse(found(['换个话题。']))
        self.assertFalse(found(prior+['我换个问题。']))
        c['source_scope']='temporary_document'
        self.assertFalse(found())
        c['source_scope']='library'
        c['text']=c['semantic_text']='这本书还讲电流表，但是不包含两种接法。'
        self.assertFalse(found())

    def test_identical_glyphs_require_a_second_independent_transcription(self):
        from PIL import Image,ImageDraw
        from io import BytesIO
        from localmm_rag import vision
        import hashlib
        slots=[dict(symbol='EEE',name='读数',id='E3')]
        def run(count=3,extra=False,closed=True):
            im=Image.new('L',(280,260),'white')
            pen=ImageDraw.Draw(im)
            if closed:pen.ellipse((118,108,162,152),outline=0,width=3)
            for base,y in ([(24,177),(202,55)] if extra else [(24,177)]):
                for i in range(count):
                    x=base+i*16
                    pen.line([(x+11,y),(x,y),(x,y+18),(x+11,y+18)],fill=0,width=3)
                    pen.line([(x,y+8),(x+8,y+8)],fill=0,width=3)
            buf=BytesIO()
            im.save(buf,format='PNG')
            return vision.repeated_mark(buf.getvalue(),slots)
        crop,loc=run()
        self.assertEqual(loc['direction'],'左下')
        self.assertEqual(loc['sha256'],hashlib.sha256(crop).hexdigest())
        self.assertIsNone(run(4))
        self.assertIsNone(run(extra=True))
        self.assertIsNone(run(closed=False))
        for answer in ['EE','eee','EEE1','',None]:
            self.assertEqual(vision.read_repeated_mark(slots,dict(mark=answer),loc),{'EEE':'无法辨认'})
        self.assertEqual(vision.read_repeated_mark(slots,dict(mark='EEE'),loc),{'EEE':'左下'})

    def test_explicit_category_selects_a_compatible_grid_not_its_sibling(self):
        from localmm_rag.source_review import irrelevant_sibling_tables
        def row(k,x,b='one'):
            return dict(chunk_id=k,book_ref=b,version='1',content_type='table',
                        text='类别\n 期间售'+x+'量(件)\n\n 12 h 售'+x+'量\n 24 h 售'+x+'量\n\n 一档\n 0\n 2\n\n 二档\n 3\n 4')
        q='把这题分成数量分级和原因两部分。'
        a,b=row('a','书'),row('b','画')
        def cut(previous):
            return irrelevant_sibling_tables(q,[previous],[a,b])
        self.assertEqual(cut('我想查这批书，为什么卖得快？'),{'b'})
        self.assertFalse(cut('这批书和画，分别怎么查？'))
        self.assertFalse(cut('如果是这批书，能否查？'))
        self.assertFalse(cut('我想查那次销售数据。'))
        b['book_ref']='second'
        self.assertFalse(cut('我想查这批书，为什么卖得快？'))
