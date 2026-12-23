"""A corrected excerpt must survive the real database, export and original lookup."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from uuid import uuid4
from unittest import TestCase
from localmm_rag import learning_notes as ln, study_task as st

class CaptureAndOpen(TestCase):
    def test_review_card_and_learner_step_are_separate(self):
        quote='动能的大小由物体的质量和运动速度共同决定。'
        text=quote+'功率与动能的意义并不相同。'
        c=dict(chunk_id='sample',version='r1',source_sha256='a'*64,book_id='primer',book_ref='p',
               text=text,semantic_text=text,pdf_page_start=7,pdf_page_end=7,content_type='text')
        index=SimpleNamespace(chunks={'sample':c})
        messages=[dict(role='user',content='怎么判断动能？'),dict(role='assistant',content='一段不能当作依据的回答。'),
            dict(role='user',content='只要质量一样，就不用看速度了。'),dict(role='assistant',content='不应写入私有尝试。')]
        ctx={'messages':messages,'omitted_messages':0}
        query='把我的错题整理成一条复习笔记。'
        r={'original_order':['sample'],'selected_ids':['sample']}
        st.review_citation(query,ctx,index,r)
        bundle=[dict(c,pdf_pages=[7,7],id='E1')]
        rec=st.retrieved_card(ctx,index,bundle,'random_trace',question=query,correction=r['review_citation'])
        steps=st.study_steps(query,ctx,index)
        self.assertEqual(steps,[dict(kind='single_factor',term='质量')])
        title=rec.pop('_excerpt_title')
        with TemporaryDirectory() as folder:
            owner=str(uuid4())
            receipt=ln.NotesStore(Path(folder)).capture(owner,str(uuid4()),title,rec,index,
               origin_digest=ln._sha(messages[0]['content']),steps=steps,
               topic_keys=ln.topic_fingerprints([m['content'] for m in messages if m['role']=='user'],rec['trace_id']))
            key=receipt['note_id']
            store=ln.NotesStore(Path(folder))
            loaded=store.get(key,owner)
            originals=store.originals(key,owner,index)
            self.assertEqual(loaded['study_steps'],steps)
            self.assertEqual(len(loaded['answer'].split('\n\n')),2)
            self.assertIn(quote,loaded['answer'])
            self.assertIn(quote,originals[0]['text'])
            self.assertIn('质量',loaded['markdown'])
            self.assertNotIn('私有尝试',loaded['markdown'])
            with self.assertRaises(KeyError):store.get(key,str(uuid4()))
            c['semantic_text']='这是被改过的资料。'
            with self.assertRaises(ValueError):store.originals(key,owner,index)

    def test_resume_example_with_literal_book_match(self):
        from localmm_rag.source_review import restated_example
        rule=r'求弹性势能时，劲度系数和形变量共同决定结果，可写成 $E=\frac{1}{2}kx^2$。'
        row=dict(text='前置文字。\n'+rule+'\n拓展。',chunk_id='k',book_ref='blue',source_kind='pdf')
        ctx=dict(messages=[dict(role='user',content='弹性势能和功怎么区分？'),
                      dict(role='assistant',content=r'这两个要区分。\(E=\frac{1}{2}kx^2\) [E2]。私下的别的事。')],omitted_messages=0)
        q='我再说一遍，你帮我挑错。只看形变量就行。'
        self.assertEqual(restated_example(q,ctx,[row]),{'k':[[6,6+len(rule)]]})
        for other in (dict(ctx,omitted_messages=1),dict(ctx,focus_pair=0),
                      dict(ctx,messages=ctx['messages'][:1]),None):
            self.assertFalse(restated_example(q,other,[row]))
        for pool in ([dict(row,source_scope='temporary_document')],[dict(row,text=rule.replace('kx','x'))],
                     [row,dict(row,chunk_id='2',book_ref='two')]):
            self.assertFalse(restated_example(q,ctx,pool))
        self.assertFalse(restated_example('换个话题，形变量怎么量？',ctx,[row]))
        self.assertFalse(restated_example('给我挑错，只看半径行吗？',ctx,[row]))

    def test_missing_current_value_never_becomes_a_blank_search(self):
        import json
        from localmm_rag import conversation
        ctx=dict(messages=[dict(role='user',content='两台电机的功率是15瓦特和18瓦特。'),
                          dict(role='assistant',content='需要比较它们的条件。')],omitted_messages=0)
        model=SimpleNamespace(generate=lambda *a,**kw:dict(content=json.dumps(dict(
             action='resolved',query='如何比较两个部件？',reason='上文'))))
        q='改一下，第二台同样是18瓦特，刚才的算法还能用吗？'
        audit={}
        self.assertEqual(conversation.resolve_question(q,ctx,model,audit),q)
        self.assertEqual(audit['conversation']['action'],'preserve_latest_measurement')
        self.assertEqual(audit['conversation']['resolved_query'],q)

    def test_multiple_arrows_require_the_orientation_and_reference_axis(self):
        from localmm_rag.source_review import directional_passage
        text='物体做圆周运动时，中点另有标记。\n向心力指向圆心，速度沿切线方向。'
        entry=dict(book_ref='c',chunk_id='s',text=text)
        q='做圆周运动，怎么画箭头才分得清？'
        prev=['向心力和速度是什么关系？']
        rq='向心力与速度的方向怎么分别画？'
        self.assertEqual(directional_passage(q,rq,prev,[entry]),{'s':[[0,len(text)]]})
        self.assertFalse(directional_passage(q,rq,prev,[dict(entry,source_scope='temporary_document')]))
        self.assertFalse(directional_passage(q,rq,[],[entry]))
        self.assertFalse(directional_passage('问另一个问题，画个箭头。',rq,prev,[entry]))
        self.assertFalse(directional_passage(q,rq,prev,[dict(entry,text='物体做圆周运动时，向心力大小由速度决定。')]))

    def test_pdf_link_also_opens_the_displayed_sheet(self):
        from localmm_rag.engine import RagEngine
        reader=RagEngine.__new__(RagEngine)
        reader._source_pdf_url=lambda e,o:o+'/source.pdf'
        src=dict(id='E1',book_ref='primer',pdf_pages=[8,9],attached_pdf_pages=[9])
        link=reader._source_line(src,'https://invalid.example')
        self.assertIn('PDF页8–9',link)
        self.assertIn('source.pdf#page=8)',link)
        self.assertIn('source.pdf#page=9)',link)
        src['attached_pdf_pages']=[7,8,10]
        self.assertEqual(reader._source_line(src,'https://invalid.example').count('#page='),1)
        reader.book_profiles={'primer':dict(title='例',locator_kind='rendered_pdf_candidates',source_kind='docx')}
        src['attached_pdf_pages']=[9]
        candidate=reader._source_line(src,'https://invalid.example')
        self.assertIn('待核验',candidate)
        self.assertNotIn('附图页',candidate)

    def test_read_labelled_panel_without_confusing_other_examples(self):
        from localmm_rag import vision
        from PIL import Image,ImageDraw
        from io import BytesIO
        import hashlib
        img=Image.new('RGB',(960,400),'white')
        draw=ImageDraw.Draw(img)
        draw.rectangle((15,65,315,350),outline='black',width=5)
        draw.rectangle((605,25,945,375),outline='black',width=5)
        stream=BytesIO()
        img.save(stream,format='PNG')
        raw=stream.getvalue()
        cut,info=vision.primary_panel(raw,'转速和功率分别写在哪里？')
        self.assertEqual(info['sha256'],hashlib.sha256(cut).hexdigest())
        self.assertLess(info['bounds'][2],600)
        self.assertGreater(info['bounds'][2],315)
        self.assertGreaterEqual(info['bounds'][3],351)
        self.assertIsNone(vision.primary_panel(raw,'两张图的转速位置相同吗？')[1])
        self.assertIsNone(vision.primary_panel(raw,'右图哪个是转速？')[1])
        self.assertIsNone(vision.primary_panel(cut,'哪个是转速？')[1])
        items=[dict(id='E1',text='AB——额定功率。\nCC——额定转速。'),dict(id='E2',text='图的说明。')]
        ids=['E1','E2']
        self.assertEqual(len(vision.named_page_fields('转速和功率分别写在哪里？',items,ids)),2)
        self.assertEqual(vision.named_page_fields('转速和功率分别写在哪里？',items,['E2','E3']),[])

    def test_retrieve_symbol_from_scoped_formula_only(self):
        refs={'a':{},'b':{}}
        text=r'式中 $\alpha=\frac{dV}{dt}$ 表示体积的变化速率。'
        c=dict(book_ref='b',semantic_text=text,pdf_page_start=1,pdf_page_end=1,heading_path=['容积分析'],content_type='text')
        chunks={'header':dict(c,book_ref='a',semantic_text='VV——贮罐体积，以升表示。'),'rule':c}
        prompts=[dict(role='user',content='贮罐体积和变化速率有什么关系？'),
                 dict(role='assistant',content=r'可以对着容积分析中的 \(\alpha\) 核对。[E1]')]
        q='能把记录的说明和方程里那个量的定义各找一处吗？'
        def run(ctx,profiles):
            r=dict(selected_ids=['header'])
            st.link_recent_equation(r,profiles,chunks,q,ctx)
            return r['selected_ids']
        ctx=dict(messages=prompts,omitted_messages=0)
        self.assertEqual(set(run(ctx,refs)),set(chunks))
        self.assertEqual(run(ctx,{'a':{}}),['header'])
        self.assertEqual(run(dict(ctx,omitted_messages=1),refs),['header'])
        self.assertEqual(run(dict(ctx,messages=prompts[:1]),refs),['header'])
        self.assertEqual(run(ctx,{'a':{},'b':dict(source_scope='temporary_document')}),['header'])
        chunks['rule']['semantic_text']=r'式中 $\beta=\frac{dV}{dt}$ 表示体积的变化速率。'
        self.assertEqual(run(ctx,refs),['header'])

    def test_second_topic_is_located_in_two_current_chapters(self):
        from localmm_rag.source_review import second_heading
        def item(n,heading,text):
            return dict(chunk_id=n,book_ref='a',heading_path=[heading],semantic_text=text,content_type='text')
        idx={'m':item('m','热量计','R——记录的温度，用读数表示。'),
             'a':item('a','物质相变','物质相变需要从多项条件进行判断。'),
             'b':item('b','物质相变的条件','材料和气压也会影响物质相变。')}
        evidence=[dict(id='E1',chunk_id='m',text=idx['m']['semantic_text'],book_ref='a')]
        r=dict(label_rule=dict(chunk_id='m',quote=idx['m']['semantic_text']),original_order=['m','a','b'])
        local='不能据此确定物质相变。随手写下的其他信息。'
        found=second_heading(local,evidence,idx,r)
        self.assertEqual(set(found),{'a','b'})
        self.assertNotIn('信息',str(found))
        self.assertFalse(second_heading(local,evidence,idx,dict(r,original_order=['m','a'])))
        idx['b']['book_ref']='not_chosen'
        self.assertFalse(second_heading(local,evidence,idx,r))
        idx['b'].update(book_ref='a',source_scope='temporary_document')
        self.assertFalse(second_heading(local,evidence,idx,r))

    def test_single_visible_attribute_is_a_learner_attempt_only(self):
        idx=SimpleNamespace(chunks={'doc':dict(semantic_text='判断是否过载还要考虑工作条件。电流大可能导致线圈过热。')})
        def collect(s):
            return st.study_steps('整理错题笔记，保留我的原思路。',dict(omitted_messages=0,messages=[dict(role='user',content=s)]),idx)
        step=collect('我只看图上电流大不大，就判作过载。')
        self.assertEqual(step,[dict(kind='judgement',term='过载',reason='电流大不大')])
        self.assertIn('只看',ln.attempted_steps(dict(study_steps=step)))
        for s in ('我只看图上名字长不长，就判作过载。','我只看年龄大不大，就判作过载。','我只看图上零件红不红，就判作过载。'):
            self.assertFalse(any('reason' in k for k in collect(s)))
        self.assertFalse(ln.valid_step(dict(kind='judgement',term='过载',reason='电流大不小'),idx))

    def test_caption_order_can_bridge_gaps_in_search_ranking(self):
        chunks={str(j):dict(book_ref='A',content_type='text',text='另一条。') for j in range(25)}
        for j,mark,step in zip([12,17,21],'ace','一二三'):
            chunks[str(j)]=dict(book_ref='A',chunk_id=str(j),source_sha256='d'*64,version='v1',
                    content_type='text',text=f'图5.7({mark}) 颗粒聚集过程的界面。',heading_path=[f'（{step}）阶段'],
                    pdf_page_start=6,pdf_page_end=6)
        def trial():
            r=dict(selected_ids=list(chunks)[:8],original_order=list(chunks))
            st.panel_series(r,{'A':{}},chunks,'这组图里为什么颗粒变得越来越大？')
            return r
        hit=trial()
        self.assertEqual(hit['panel_series_ids'],['12','17','21'])
        self.assertEqual(len(hit['selected_ids']),10)
        self.assertTrue(set(list(chunks)[:5])<=set(hit['selected_ids']))
        chunks['17']['heading_path']=['（四）阶段']
        self.assertNotIn('panel_series_ids',trial())
        chunks['17']['heading_path']=['（二）阶段']
        chunks['21']['version']='v2'
        self.assertNotIn('panel_series_ids',trial())

    def test_cross_page_sequence_also_keeps_the_opening_panel(self):
        data={k:dict(book_ref='A',chunk_id=k,source_sha256='a'*64,version='v1',
                content_type='text',text=f'图9.8({k}) 蒸发过程中的界面在变化。',
                pdf_page_start=2+int(k in 'cd'),pdf_page_end=2+int(k!='a')) for k in 'abcd'}
        r=dict(selected_ids=['b','c'],original_order=['b','c'])
        st.panel_series(r,{'A':{}},data,'对比同一组图里两个阶段的界面。')
        self.assertEqual(r.get('panel_series_ids'),list('abcd'))
