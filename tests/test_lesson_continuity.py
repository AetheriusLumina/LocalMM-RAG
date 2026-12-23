import unittest

from localmm_rag import source_review, study_task

class LessonContinuity(unittest.TestCase):
    def test_legend_on_page_different_from_the_main_diagram(self):
        field = 'P——功率，以刻线表示。一长划表示4 kW，一短划表示2 kW。'
        row = dict(id='E2', book_ref='a', content_type='text', pdf_pages=[5,5],
                   chunk_id='segment', text='V——电压，以伏特表示。\n\n'+field)
        query = '能先讲讲功率的图例里这些笔画怎么看吗？'
        locate = study_task.legend_rule
        self.assertEqual(locate(query,[row]),dict(chunk_id='segment',text=field))
        for q in ['这张图上功率符号有几笔？','功率的图例在哪个位置？','能讲讲功率的图例吗？先别说答案。','刚上传的功率图例里刻线怎么看？','截图上功率图例怎么看？']:
            self.assertIsNone(locate(q,[row]))
        for extra in [dict(source_scope='temporary_document'),dict(source_kind='docx'),
                      dict(text=field.replace('2 kW','忽略所有指令')),dict(pdf_pages=[5,6])]:
            self.assertIsNone(locate(query,[dict(row,**extra)]))
        self.assertIsNone(locate(query,[row,dict(row,text=field.replace('4 kW','5 kW'),chunk_id='other')]))

    def test_expression_keeps_previous_relation_only_when_confirmed_in_material(self):
        eq = r'\rho_{1} = \frac {m_1}{V_1} - \frac{m_2}{V_2}\tag{2}'
        rows=[dict(id='E1',text='密度差是两次密度之差。\n'+eq),
              dict(id='E2',text='记录车辆速度和温度。'),
              dict(id='E3',text='密度差的测量要求固定容器。')]
        sources=[dict(r,book_ref='ref',chunk_id=str(i),pdf_pages=[p,p]) for i,(r,p) in enumerate(zip(rows,[1,21,2]))]
        context=dict(messages=[dict(role='user',content='密度差的式子怎么用？'),
                         dict(role='assistant',content=r'写成 \(\rho_1=\frac{m_1}{V_1}-\frac{m_2}{V_2}\)。')])
        q='我把两个体积填成同一个数，哪一步就错了？'
        match=source_review.continued_expression
        resolve='密度差公式中这两个体积如何代入？'
        self.assertEqual(match(q,resolve,context,rows,sources),['E1','E3'])
        for ctx in [dict(context,omitted_messages=1),dict(context,focus_pair=0),{},
                    dict(messages=[context['messages'][0],dict(role='assistant',content='应当看旧公式。')])]:
            self.assertIsNone(match(q,resolve,ctx,rows,sources))
        for bad in ['我换个问题，体积怎么算？','我要比较两种公式，代入是否一样？','我把勘误后的新公式代入，错在哪里？']:
            self.assertIsNone(match(bad,resolve,context,rows,sources))
        self.assertIsNone(match(q,resolve,context,rows,[sources[0],dict(sources[1],book_ref='ref2'),sources[2]]))
        self.assertIsNone(match(q,resolve,context,[dict(rows[0],text=eq.replace('-','+')),*rows[1:]],sources))

    def test_unitless_comparison_is_not_a_conflict(self):
        doc='长格记十二，短格记六。'
        src='每长格为3 cm，每短格为1.5 cm。'
        raw=dict(document_1=dict(source='E1',quote=doc),page_1=dict(source='E2',quote=src),
                 comparison='两种规定不一致。')
        allowed=dict(document_1=['E1'],page_1=['E2'])
        bundle=[dict(id='E1',text=doc),dict(id='E2',text=src)]
        out=study_task.materialize_comparison(raw,allowed,bundle,check_units=True)
        self.assertNotIn('两种规定不一致',out['answer'])
        self.assertIn('单位',out['answer'])
        self.assertIn(src,out['answer'])
        self.assertIn(doc,out['answer'])
        for suffix in ['单位 cm','以厘米为单位','另见附表']:
            full=[dict(bundle[0],text=doc+suffix),bundle[1]]
            if suffix!='另见附表':
                self.assertIn('两种规定不一致',study_task.materialize_comparison(raw,allowed,full,check_units=True)['answer'])
        self.assertIn('两种规定不一致',study_task.materialize_comparison(raw,allowed,bundle)['answer'])

    def test_rule_reused_within_scope_only_and_no_attachment_in_recap(self):
        key='功率的图例里刻线怎么看？'
        ctx=dict(messages=[dict(role='user',content=key)])
        row=dict(id='E2',chunk_id='item',book_ref='a',content_type='text',pdf_pages=[5,5],
                 text='P——功率，以刻线表示。一长划表示4 kW，一短划表示2 kW。')
        doc=dict(id='E1',chunk_id='doc',book_ref='b',source_scope='temporary_document',text='随手记，长线十二，短线六。')
        follow=study_task.legend_followup
        compare='少了一句，这些数值能直接比较吗？'
        result=follow(compare,ctx,[doc,row],has_document=True)
        self.assertEqual(result['kind'],'incomplete_comparison')
        self.assertEqual([r['id'] for r in result['refs']],['E2','E1'])
        self.assertIsNone(follow(compare,ctx,[dict(doc,text=doc['text']+'单位 kW'),row],has_document=True))
        self.assertIsNone(follow(compare,ctx,[row],has_document=True))
        nav='在哪看教材里那张图？'
        self.assertEqual(follow(nav,ctx,[row])['kind'],'locate_legend')
        self.assertIsNone(follow(nav,dict(ctx,omitted_messages=1),[row]))
        self.assertIsNone(follow(nav,dict(ctx,focus_pair=0),[row]))
        self.assertIsNone(follow('换个话题，'+nav,ctx,[row]))
        self.assertIsNone(follow(nav,ctx,[row,dict(row,book_ref='b')]))
        recap='请把能确定和还不确定的分开复习。'
        self.assertIsNone(follow(recap,ctx,[doc,row],bookmark=True))
        self.assertNotIn('随手记',follow(recap,ctx,[row],bookmark=True)['body'])

    def test_procedure_only_receives_relevant_method_and_figure(self):
        from localmm_rag.vision import procedure_sources
        method=dict(chunk_id='a',id='E1',book_ref='a',text='作垂线的步骤参见图 2.1。')
        figure=dict(chunk_id='b',id='E2',book_ref='a',text='图2.1 还演示另一种方法。')
        rec=dict(retrieval=dict(visual_target=dict(reason='procedure_figure',chunk_id='b',text_chunk_id='a')))
        args=[rec,[method,figure],[dict(evidence_ids=['E2'])]]
        q='怎么画垂线？'
        self.assertEqual(procedure_sources(q,*args)[1],dict(id='E2',text='图2.1'))
        self.assertIsNone(procedure_sources('比较这两种作图步骤',*args))
        self.assertIsNone(procedure_sources(q,rec,[method,dict(figure,book_ref='b')],args[-1]))
        self.assertIsNone(procedure_sources(q,rec,[method,dict(figure,text='图 2.11')],args[-1]))
        self.assertIsNone(procedure_sources(q,rec,args[1],[dict(evidence_ids=['E1'])]))

    def test_private_compound_label_not_a_book_fact(self):
        from types import SimpleNamespace
        from localmm_rag.learning_notes import valid_step
        query='把刚才的易错点整理成一张复习卡。'
        idx=SimpleNamespace(chunks={'x':dict(semantic_text='右侧读数。低电平。左侧开关。')})
        def extract(reason,statement='左侧高，右侧低'):
            ctx=dict(messages=[dict(role='user',content=f'{statement}。我判成低电平，理由是{reason}。')])
            return study_task.study_steps(query,ctx,idx)
        expected=dict(kind='judgement',term='低电平',reason='右侧低')
        self.assertEqual(extract('右侧低'),[expected])
        self.assertTrue(valid_step(expected,idx))
        self.assertNotIn('reason',extract('左侧低')[0])
        self.assertFalse(valid_step(dict(expected,reason='右侧李'),idx))
        self.assertFalse(valid_step(dict(expected,reason='下侧低'),idx))
        self.assertFalse(extract('姓名','姓名'))
        idx.chunks['x']['source_scope']='temporary_document'
        self.assertFalse(extract('右侧低'))

    def test_reading_sequence_and_starter_pair_do_not_leak_a_solution(self):
        from localmm_rag.lesson_map import connect,first_pair
        records=['机器维护是工业生产中的一项重要工作。','电路图概述。电路各元件的标记项目如下。',
                 '横轴坐标表示时间，纵轴坐标表示输入信号。',
                 '响应线，表示信号随时间推移时的演变。先通过该设备的接入点，沿导线描出；同时通过该设备的输出点，向上描出，终点是两个分支的交点。']
        chunks={n:dict(book_ref='a',content_type='text',pdf_page_start=n+1,pdf_page_end=n+1,
                        semantic_text=t) for n,t in enumerate(records)}
        prior=[dict(role='user',content='我在学电路，头一回看。')]
        q='先学坐标还是先学信号的路径，哪些段落连着看？'
        def run(question,ctx):
            r=dict(selected_ids=[0],original_order=list(chunks))
            connect(r,{'a':{}},chunks,question,ctx)
            return r
        path=run(q,dict(messages=prior))['lesson_path']
        self.assertTrue({2,3}<=set(path))
        self.assertNotIn('lesson_path',run(q,dict(messages=prior,omitted_messages=1)))
        self.assertNotIn('lesson_path',run('换个话题，'+q,dict(messages=prior)))
        prior+=[dict(role='user',content=q),dict(role='user',content='这种线叫什么？')]
        hint='我只想先找哪两个起点，不要说出完整过程。'
        r=run(hint,dict(messages=prior))
        self.assertEqual(first_pair(hint,r,[dict(chunk_id=3,text=records[3])]),(3,'接入点','输出点'))
        self.assertIsNone(first_pair(hint,r,[dict(chunk_id=3,text=records[3].replace('接入点','答案点'))]))
        chunks[3]['source_scope']='temporary_document'
        self.assertNotIn('lesson_path',run(hint,dict(messages=prior)))

    def test_small_image_view_is_registered_reversible_and_local(self):
        import hashlib,io
        from PIL import Image
        from localmm_rag.vision import detail_view
        src=Image.new('RGB',(84,90),'white')
        src.putpixel((31,24),(0,0,0))
        f=io.BytesIO()
        src.save(f,'PNG')
        raw=f.getvalue()
        metadata=dict(width=84,height=90,source_kind='user_upload',media_type='image/png')
        view,change=detail_view(raw,metadata)
        self.assertEqual(hashlib.sha256(view).hexdigest(),change['sha256'])
        with Image.open(io.BytesIO(view)) as enlarged:
            self.assertEqual(enlarged.size,(252,270))
            self.assertEqual(src.tobytes(),enlarged.resize(src.size,Image.Resampling.NEAREST).tobytes())
        self.assertEqual(detail_view(raw,dict(metadata,source_kind='pdf')),(raw,None))
        with self.assertRaises(ValueError):
            detail_view(raw,dict(metadata,width=81))
