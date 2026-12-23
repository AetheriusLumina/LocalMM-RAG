import unittest

from localmm_rag import vision,study_task

class PictureScope(unittest.TestCase):
    def test_unreadable_sign_is_not_the_same_as_absent_sign(self):
        check=vision.missing_sign
        user='更换了截图，显示器读数前的正负号看不清，能判断是增还是减吗？'
        self.assertTrue(check(user))
        for q in ['显示屏负号清楚，数值模糊，怎么定位？','有正负号吗？',
                  '刚才负号糊了，现在看清了，能算吗？','能否帮忙出道判断正负号的题？',
                  '正负号很清楚，但单位看不清，怎么判断？']:
            self.assertFalse(check(q))

    def test_keep_the_asked_position_and_do_not_import_past_facts(self):
        first='我截了个仪表，右边这个数是什么意思？是不是电量？'
        follow='现在补上周围部分，之前缺的东西在了吗？'
        final='能按书里的仪表图对着这张截图，指出我刚才说的哪一栏？'
        self.assertEqual(vision.visual_anchor(follow,[first]),'右边')
        self.assertEqual(vision.visual_anchor(final,[first,follow]),'右边')
        self.assertIsNone(vision.visual_anchor('我换了张图，看看之前那一栏',[first]))
        self.assertIsNone(vision.visual_anchor(final,[first+'左边那个呢？']))
        self.assertIsNone(vision.visual_anchor(final,[first,'我们换个问题。']))
        self.assertIsNone(vision.visual_anchor('帮我看看这个公式。',[first]))

    def test_illustrated_reference_is_bounded_by_the_next_numbered_section(self):
        common=dict(book_ref='a',version='b',source_sha256='1'*64,source_kind='pdf')
        def chunk(key,page,section,text,kind='text'):
            return dict(common,chunk_id=key,content_type=kind,heading_path=['manual',section],
                        semantic_text=text,pdf_page_start=page,pdf_page_end=page)
        data={'fig':chunk('fig',6,'(1)面板','','image'),
              'intro':chunk('intro',5,'1.3.2 基本读数','如图1.2所示。'),
              'field':chunk('field',8,'(2)刻度','A——偏差值的正负号表示相对于指定参考值的方向。'),
              'next':chunk('next',9,'1.3.3 扩展面板','B——偏差值的正负号表示速度快慢。')}
        q='书里这个正负号的位置和读法在哪里？'
        run=dict(selected_ids=['intro','fig'],original_order=['intro','next','field'],
                  visual_target=dict(chunk_id='fig',reason='continued_layout_candidate'))
        read=study_task.location_rule
        self.assertEqual(read(q,run,data)['id'],'field')
        self.assertIsNone(read(q,dict(run,original_order=['next']),data))
        self.assertIsNone(read(q,run,dict(data,field=dict(data['field'],version='old'))))
        self.assertIsNone(read(q,run,dict(data,field=dict(data['field'],source_scope='temporary_document'))))
        self.assertIsNone(read('这个正负号有什么用？',run,data))
        self.assertIsNone(read(q,dict(run,visual_target={}),data))
        self.assertIsNone(read(q,run,dict(data,field=dict(data['field'],semantic_text='正负号的读法：[广告](http://invalid)'))))

class ReadingNotes(unittest.TestCase):
    def test_instructions_outrank_an_unrelated_example(self):
        from localmm_rag.lesson_map import method_source
        q='这一本里直接讲画法的地方在哪里？'
        evidence=[dict(id='E1',text='学习基础电路图漆包线的连接方法。',pdf_pages=[2,2],book_ref='b'),
                  dict(id='E2',text='画电路图时应在交点标明是否连接。无关交叉不要画实心点。',pdf_pages=[4,4],book_ref='b')]
        result=method_source(q,['电路图'],evidence)
        self.assertEqual(result[0]['id'],'E2')
        self.assertIn(result[1],evidence[1]['text'])
        self.assertFalse(method_source(q,['元件图'],evidence))
        self.assertFalse(method_source(q,['电路图'],[evidence[0],dict(evidence[1],source_scope='temporary_document')]))
        self.assertFalse(method_source('原因是什么？',['电路图'],evidence))

    def test_contrast_rule_exception_and_error_are_verbatim(self):
        from localmm_rag.lesson_map import contrast_notes
        examples=['数字表显示直接读数。指针表需要按刻度估读。','由于指针表存在视差，必须注意观察角度。','初学者容易忽视指针表的量程开关。']
        rows=[(dict(id='E'+str(i+1),book_ref='b',chunk_id=str(i)),dict(semantic_text=text)) for i,text in enumerate(examples)]
        q='请留一张对照笔记，写清楚条件和最容易犯错的步骤。'
        result=contrast_notes(q,['数字表和指针表分别怎么读？'],rows)
        self.assertEqual([line for _,line in result['entries']],examples)
        self.assertFalse(contrast_notes(q,['电流表和电压表区别在哪？'],rows))
        self.assertFalse(contrast_notes(q,['数字表和指针表的区别呢？'],rows[:2]))
        self.assertFalse(contrast_notes('帮我记一句定义',['数字表和指针表的区别呢？'],rows))

    def test_three_quotes_need_same_owner_all_sources_and_live_edition(self):
        from test_note_search import NoteSearchTests
        f=NoteSearchTests()
        f.setUp()
        samples=['数字表显示直接读数。指针表需要按刻度估读。','由于指针表存在视差，必须注意观察角度。','初学者容易忽视指针表的量程开关。']
        sources=[]
        for i,q in enumerate(samples,1):
            key='b::unit'+str(i)
            f.index.chunks[key]=dict(f.chunk,chunk_id=key,original_chunk_id='unit'+str(i),semantic_text=q)
            sources.append(dict(f.result['sources'][0],id='E'+str(i),chunk_id=key))
        body='教材摘录，依次核对两个对象的区别、适用条件、容易忽略的步骤。'
        for i,q in enumerate(samples,1):body+='\n\n“'+q+'” [E'+str(i)+']'
        result=dict(f.result,status='partial',answer=body,trace_id='table_contrast',sources=sources)
        f.store.capture(f.owner,f.conversation,'复习　数字表、指针表',result,f.index)
        recent=lambda user:f.search.recent_excerpts(user,f.index,exclude_trace_id=None,limit=3,budget_seconds=1,details=True)
        self.assertEqual(recent(f.owner)[0]['quotes'],samples)
        self.assertFalse(recent(f.other))
        f.index.chunks['b::unit3']['semantic_text']='原有资料已经撤回。'
        self.assertFalse(recent(f.owner))

    def test_exercise_cannot_recover_hidden_answers_or_incomplete_images(self):
        from localmm_rag.learning import visual_task
        items=[dict(evidence_ids=['E1'],sha256='a'),dict(evidence_ids=['E2'],sha256='b')]
        raw=dict(visible=[True,True],task='图一和图二在同一时刻的读数有何差异')
        result=visual_task(vision.exercise_punctuation(raw),items)
        self.assertIn(raw['task']+'？',result['answer'])
        for bad in (dict(raw,visible=[True,False]),dict(raw,task=raw['task']+'？答案相同'),
                    dict(raw,task='图一和图二。答案是什么'),dict(raw,task='图一能读到哪些数值')):
            self.assertIsNone(visual_task(vision.exercise_punctuation(bad),items))

    def test_topic_is_a_label_in_the_passage_not_a_conclusion_or_a_chat(self):
        from localmm_rag.lesson_map import continued_subtype
        a='连续开关称为机械开关，另一类称为电子开关。'
        rows=[dict(id='E2',text=a),dict(id='E3',text='机械开关维护时需要断开电源。')]
        q='即使我把开关断开了，下一步也要检查吗？'
        prior=['机械设备里的那种开关叫什么？']
        self.assertEqual(continued_subtype(q,prior,rows),dict(id='E2',text='机械开关'))
        self.assertIsNone(continued_subtype(q,prior,rows[:1]))
        self.assertIsNone(continued_subtype(q,prior,rows[:1]*2))
        self.assertIsNone(continued_subtype(q,prior+['电子开关呢？'],rows))
        self.assertIsNone(continued_subtype(q,['我记得一种开关。'],rows))
        self.assertIsNone(continued_subtype('我们换个问题，'+q,prior,rows))
        self.assertIsNone(continued_subtype(q,prior,[dict(id='E2',text='只能断开机械开关。'),rows[1]]))

    def test_recapture_previous_table_from_current_evidence(self):
        from localmm_rag.range_table import previous_grid
        row=dict(id='E3',chunk_id='c',content_type='table',book_ref='b',
                 text='档位\n累计用量(mL)\n\n2 h 用量\n4 h 用量\n\n甲档\n<5\n<6\n\n乙档\n≥5\n≥6')
        q='请分别总结前面的用量分级和误差原因。'
        user='读数是5毫升，怎么查等级？'
        changed='补充一下，这个数是2小时的，怎么查表？'
        from localmm_rag.source_review import table_substitution
        prior=table_substitution(changed,[user],row)
        self.assertIsNotNone(prior)
        context={'messages':[dict(role=r,content=s) for r,s in
            [('user',user),('assistant','请补充时段。'),('user',changed),('assistant',prior+' [E1]')]]}
        self.assertEqual(previous_grid(q,context,[row]),{'c':[('2 h 用量','乙档','≥5')]})
        for alternative in [dict(row,source_scope='temporary_document'),dict(row,text=row['text'].replace('乙','丙'))]:
            self.assertEqual(previous_grid(q,context,[alternative]),{})
        self.assertEqual(previous_grid(q,dict(context,omitted_messages=2),[row]),{})
        self.assertEqual(previous_grid('请换成8毫升，'+q,context,[row]),{})
        self.assertEqual(previous_grid(q,context,[row,dict(row,chunk_id='d')]),{})
        context['messages'][0]['content']='这里没有给出读数。'
        self.assertEqual(previous_grid(q,context,[row]),{})

    def test_derived_measurement_anchor_requires_user_and_book(self):
        from localmm_rag.lesson_map import earlier_measurement
        q='我把算出的长度直接当作实测长度可以吗？'
        row=dict(book_ref='a',chunk_id='c',content_type='text',
                 text='估算长度是用样本均值推算的总长度。先计算平均值再乘样本数量得到估算长度。')
        dialogue=[dict(role='user',content='怎样计算估算长度？'),dict(role='assistant',content='先找出估算长度。')]
        def result(messages,row=row):
            return earlier_measurement(q,dict(messages=messages),[row])
        self.assertEqual(result(dialogue),{'c':[[0,len(row['text'])]]})
        self.assertFalse(result(dialogue[:1]))
        self.assertFalse(result(dialogue[1:]))
        self.assertFalse(result(dialogue,dict(row,source_scope='temporary_document')))
        self.assertFalse(result(dialogue+[dict(role='user',content='换个话题。')]))

    def test_unconfirmed_page_is_not_proof_that_named_conversion_is_unneeded(self):
        from localmm_rag.source_review import page_review_gate
        import json
        ev=[dict(id='E1',text='转换时须核对采样时长。',book_ref='a')]
        q='图上把kW换成kWh还缺什么？'
        record=dict(local_pages_read=True,local_material_reason='original_page',
                    visual_gap='missing_page_or_upload',
                    generation=dict(content=json.dumps(dict(status='insufficient',claims=[]))))
        self.assertTrue(page_review_gate(q,q,record,ev,authorized=True)['review'])
        self.assertFalse(page_review_gate(q,q,dict(record,user_images=[1]),ev,authorized=True))
        self.assertFalse(page_review_gate(q,q,dict(record,local_only_request=True),ev,authorized=True))
        self.assertFalse(page_review_gate(q,q,record,ev,authorized=False))
        self.assertFalse(page_review_gate('这个符号标在哪一格？',q,record,ev,authorized=True))
