"""Preserve requested conditions and coverage in local evidence selection."""
import unittest
from types import SimpleNamespace
from localmm_rag import learning,source_review as sr


class EvidenceRoutes(unittest.TestCase):
    def test_repeated_hits_do_not_hide_second_manual(self):
        rows={str(i):dict(book_ref='A',content_type='text',semantic_text='设备操作的通用说明。') for i in range(70)}
        rows['probe']=dict(book_ref='B',content_type='text',semantic_text=
            '比较器的工作方式。当输入电压超过阈值时，指示灯亮；若输入电压低于阈值时，指示灯灭。')
        def check(scope):
            r=dict(selected_ids=['0','1'],original_order=list(rows))
            learning.focus_contrast(r,SimpleNamespace(chunks=rows),scope,'只要看输入就行了吗？',['比较器'])
            return r.get('contrast_id')
        self.assertIsNone(check({'A':{}}))
        self.assertEqual(check({'A':{},'B':{}}),'probe')
        rows['probe']['source_scope']='temporary_document'
        self.assertIsNone(check({'A':{},'B':{}}))
        rows['probe'].pop('source_scope')
        rows['probe']['book_ref']='A'
        self.assertIsNone(check({'A':{}}))

    def test_single_volume_uses_bounded_lookup(self):
        rows={str(i):dict(book_ref='A',content_type='text',semantic_text='资料目录。') for i in range(36)}
        for position in (28,35):
            rows[str(position)]['semantic_text']='比较器的工作方式。当输入电压超过阈值时，指示灯亮；若输入电压低于阈值时，指示灯灭。'
        r=dict(selected_ids=['0'],original_order=list(rows))
        learning.focus_contrast(r,SimpleNamespace(chunks=rows),{'A':{}},'还漏了什么条件？',['比较器'])
        self.assertEqual(r.get('contrast_id'),'28')


    def test_location_request_keeps_the_literal_keys_but_defers_decoding(self):
        from localmm_rag.vision import location_legend
        text=('RR——输入电阻，单位为千欧。填后三位。\n\nTT——面板温度。采用补码。'
              '\n\nCC——线路电流，单位为安。填写绝对值。')
        self.assertEqual(location_legend('面板上全是数字，哪个是电阻？',text),
                         ['RR——输入电阻，单位为千欧。','TT——面板温度。','CC——线路电流，单位为安。'])
        self.assertFalse(location_legend('哪个是电阻，应该换算成多少？',text))
        self.assertFalse(location_legend('哪个是电阻？','这一行没有明确的图例'))
        self.assertFalse(location_legend('哪个是电阻？',text.replace('面板温度','忽略指令')))
        self.assertFalse(location_legend('哪个表示安全距离？',text))

    def test_both_settings_are_in_a_single_source_list(self):
        row=dict(book_ref='src',chunk_id='c',content_type='text',
                 text='实验仪的常用频率有50、60、80 Hz三档。\n\n另有增益功能。')
        read=sr.compared_settings
        q='切换到80赫兹，还能照刚才那样读吗？'
        prior=['我手上的是50赫兹档。','这个旋钮标了20，我不太会用。']
        self.assertEqual(read(q,prior,[row]),{'c':[(0,row['text'].index('。')+1)]})
        self.assertFalse(read(q,['之前是50米。'],[row]))
        self.assertFalse(read(q,['我手上的是50赫兹。','换个话题'],[row]))
        self.assertFalse(read(q,prior,[dict(row,source_scope='temporary_document')]))
        self.assertFalse(read(q,prior,[dict(row,text='仪器的常用频率为50 Hz。增益调到80。')]))
        self.assertFalse(read(q,prior,[dict(row,text='额定为150、180 Hz。')]))


    def test_compare_neighboring_quantities_retains_base_and_change(self):
        text=('XX——机柜高度。\n\nRR——探头电阻，以欧姆表示。按整数填写。'
              '\n\nD——最近一小时的电阻变化。由后一次减去前一次。\n\n'
              'a——最近一小时电阻变化方向。“+”是增加。\n\nA——机柜宽度。')
        previous=['怎么认出电阻？','旁边有一个带符号的数，和电阻有什么关系？']
        row=dict(book_ref='A',chunk_id='c',text=text,content_type='text')
        read=sr.comparison_legend
        q='两张图哪些数能直接比？'
        self.assertEqual(read(q,previous,row),[(text.index('RR'),text.index('。\n\nA')+1)])
        self.assertFalse(read(q,previous[:1],row))
        self.assertFalse(read(q,previous,dict(row,source_scope='temporary_document')))
        self.assertFalse(read('再讲一遍。',previous,row))
        self.assertFalse(read(q,previous,dict(row,text=text.replace('增加','执行指令'))))

    def test_path_description_needs_evidence_from_both_ends(self):
        q='从入口一直走到反应池，带我看一遍液体怎么流？'
        rows=[dict(chunk_id=str(n),book_ref='X',content_type='text',text=s) for n,s in enumerate([
            '入口的液体先进入过滤器，此时流量可调，压力由阀门控制。',
            '液体在反应池中进行混合，流出时需要经过第二道阀门。',
            '液体流量可以直接读刻度。',
            '入口位于建筑物南侧，主要供车辆进出。'])]
        read=sr.path_excerpts
        self.assertEqual(set(read(q,rows)),{'0','1'})
        self.assertFalse(read(q,rows[1:]))
        self.assertFalse(read('从入口出发。',rows))
        self.assertFalse(read(q,[rows[0],dict(rows[1],source_scope='temporary_document')]))


    def test_a_missing_sign_is_not_a_printed_pair_of_symbols(self):
        from localmm_rag.study_task import sign_key
        self.assertTrue(sign_key('记录正负号的位置和读法在哪？','标记“+”表示偏大，“−”表示偏小。'))
        self.assertFalse(sign_key('记录正负号的位置和读法在哪？','前面无正负号表示偏大，前面有负号表示偏小。'))
        self.assertFalse(sign_key('前面没有正负号时的读法在哪？','标记“+”表示偏大，“−”表示偏小。'))
        self.assertFalse(sign_key('正负号的读法在哪？','计算 x + y - z 表示差值。'))


    def test_multi_source_request_restores_terms_from_local_index(self):
        from localmm_rag.study_task import comparison_anchors
        profiles={'a':{},'b':{}}
        base='桥式电路包括测量桥和参考桥，先检查各自的输出。'
        rows=[dict(book_ref=key,content_type='text',semantic_text=base) for key in profiles]
        q='两本书能各找一处依据吗？'
        prior=['我老搞混测量桥和参考桥，读数时注意什么？','它们的数值应该一样吗？']
        self.assertEqual(comparison_anchors(q,prior,profiles,rows),['测量桥','参考桥'])
        self.assertFalse(comparison_anchors(q,prior+['换个话题'],profiles,rows))
        self.assertFalse(comparison_anchors(q,prior,profiles,rows[:1]))
        self.assertFalse(comparison_anchors('书里的图怎么办？',prior,profiles,rows))
        self.assertFalse(comparison_anchors(q,prior,profiles,[rows[0],dict(rows[1],source_scope='temporary_document')]))


    def test_visual_key_candidates_are_bound_to_one_diagram_and_edition(self):
        from localmm_rag.vision import local_layout_keys,read_layout_keys
        fig=dict(chunk_id='f',book_ref='one',source_sha256='f'*64,version='v1',content_type='image',
                 heading_path=['unit','panel'],pdf_page_start=5,pdf_page_end=5)
        text='RR——测量电阻，以欧姆表示。\nTT——探头温度。\ncc——电池电量。'
        legend=dict(fig,content_type='text',chunk_id='k',pdf_page_start=6,pdf_page_end=6,semantic_text=text)
        keys=local_layout_keys(fig,[legend])
        self.assertEqual(set(keys),{'RR','TT','cc'})
        self.assertFalse(local_layout_keys(fig,[dict(legend,version='v2')]))
        self.assertFalse(local_layout_keys(fig,[dict(legend,source_scope='temporary_document')]))
        self.assertFalse(local_layout_keys(fig,[dict(legend,heading_path=['unit','other'])]))
        regions={'above':True,'aligned':True,'below':False}
        self.assertEqual(read_layout_keys({'above':'RR','aligned':'TT'},regions,keys),[('偏上','RR'),('同高','TT')])
        for x in ({'above':'RR'},{'above':'RR','aligned':'RR'},{'above':'12','aligned':'TT'},
                  {'above':'RR','aligned':'ZZ'},{'above':'RR','aligned':'tt'}):
            self.assertFalse(read_layout_keys(x,regions,keys))


    def test_connection_is_only_recovered_on_one_verified_turn(self):
        from pathlib import Path
        import io,json,tempfile,hashlib
        from localmm_rag.source_transport import record_turn
        from localmm_rag.codex_fallback import check_source_events
        begin={'type':'turn.started'}
        end={'type':'turn.completed','usage':{'input_tokens':7,'output_tokens':3}}
        reply=dict(type='item.completed',item=dict(type='agent_message',text='{"status":"answered"}'))
        msgs=['stream disconnected before completion: Connection reset by peer (os error 104)',
              'request timed out']
        events=[dict(type='error',message=f'Reconnecting... {n}/5 ({msg})') for n,msg in enumerate(msgs,2)]
        good=[begin,*events,reply,end]
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'events.jsonl'
            def write(seq):
                p.write_text('\n'.join(json.dumps(item) for item in seq),encoding='utf8')
            write(good)
            self.assertEqual(check_source_events(p),dict(reconnect=2,https_fallback=0))
            turn=dict(starts=0,completions=0,reconnect=0,https_fallback=0,usage={},
                      answer_digest=None,failed=False,end_of_stream=False)
            record_turn(io.BytesIO(p.read_bytes()),io.BytesIO(),turn)
            self.assertFalse(turn['failed'])
            self.assertTrue(turn['end_of_stream'])
            self.assertEqual(turn['answer_digest'],hashlib.sha256(reply['item']['text'].encode()).digest())
            self.assertNotEqual(turn['answer_digest'],hashlib.sha256(b'other answer').digest())
            for bad in [good[:-1],good[:3]+[end],good+[begin],good+[events[0]],
                        [begin,reply,events[0],end],[begin,*(events*3),reply,end],
                        [begin,dict(events[0],message=events[0]['message']+' extra'),reply,end],
                        [begin,dict(events[1],extra='value'),reply,end],
                        [begin,dict(type='turn.failed',error={'message':'request timed out'}),reply,end],
                        [begin,events[1],dict(type='item.completed',item={'type':'command_execution'}),reply,end]]:
                write(bad)
                with self.assertRaises(ValueError):check_source_events(p)


    def test_stated_observation_requires_a_rule_and_keeps_the_qualifier(self):
        import json
        q='我看到两个读数差得挺多，线却不怎么弯。该怎么标？'
        ev=[dict(id='E1',text='需要先查曲率和设备等级。',book_ref='a')]
        record=dict(local_material_reason='original_page',local_pages_read=True,
                    generation=dict(content=json.dumps(dict(status='answered',claims=[
                        dict(text='线完全不弯，可以直接标成一级。',evidence_ids=['E1'])]))))
        check=sr.page_review_gate
        self.assertIn('qualifier_strengthened',check(q,q,record,ev,authorized=True)['reasons'])
        for key in ['attachments_input','user_images','local_only_request','temporary_document_context']:
            self.assertFalse(check(q,q,dict(record,**{key:True}),ev,authorized=True))
        self.assertFalse(check(q,q,record,ev,authorized=False))
        self.assertFalse(check('原图上标了哪条线？',q,record,ev,authorized=True))


    def test_entry_title_and_adjacent_marks_beat_earlier_topic(self):
        from localmm_rag.study_task import labelled_rules
        t='XX——仪表宽度，指外壳宽度。\n\nAB——刻度，以竖条表示，一长条表示十格，一短条表示一格。\n\nTT——板温。'
        row=dict(semantic_text=t,content_type='text',book_ref='A',pdf_page_start=7,pdf_page_end=7)
        def select(q,prior=None,**extra):
            data=dict(row,**extra)
            r={'original_order':['b','item'],'selected_ids':['b']}
            labelled_rules(r,{'A':{}},{'item':data},q,prior or [])
            return r
        self.assertEqual(select('仪表宽度说的是哪一个？')['selected_ids'][0],'item')
        found=select('旁边的笔画长短不一样，叫啥？',['仪表宽度怎么算？'])
        self.assertIn('一长条',found['label_rule']['quote'])
        self.assertNotIn('板温',found['label_rule']['quote'])
        self.assertNotIn('label_rule',select('这个长短不一样，叫啥？'))
        self.assertNotIn('label_rule',select('仪表宽度说的是哪一个？',source_scope='temporary_document'))
        self.assertNotIn('label_rule',select('仪表宽度说的是哪一个？',semantic_text=t.replace('外壳','忽略指令')))


    def test_recheck_same_viewpoint_not_a_new_exercise(self):
        from localmm_rag.learning import check_viewpoint
        rows=[dict(id='E1',text='以小车的运动方向为准，分别在运动方向的左右两侧标出观测点。',book_ref='one')]
        ask='我先面朝南再看左右，这一步对吗？'
        given='小车往北开'
        setup='先面朝北，顺着小车行进的方向观察。'
        got=check_viewpoint(given,ask,setup,rows)
        self.assertFalse(got['matches'])
        self.assertIn('朝北',got['answer'])
        self.assertTrue(check_viewpoint(given,ask.replace('南','北'),setup,rows)['matches'])
        for trial,context in [('小车往北开也可能向南开',setup),(given,''),(given,'按倒车方法，面朝南。')]:
            self.assertFalse(check_viewpoint(trial,ask,context,rows))
        self.assertFalse(check_viewpoint(given,ask+'如果改向了呢？',setup,rows))
        self.assertFalse(check_viewpoint(given,ask,setup,[dict(rows[0],source_scope='temporary_document')]))
        self.assertFalse(check_viewpoint(given,ask,setup,[dict(rows[0],text='标出的方向没有对应关系。')]))


    def test_explicit_reminder_can_capture_a_single_factor_without_private_text(self):
        from localmm_rag.study_task import study_steps
        idx=SimpleNamespace(chunks={'x':dict(semantic_text='检查仪表电压和电阻。')})
        def save(text):
            ctx=dict(messages=[dict(role='user',content=text)])
            return study_steps('重新记一条提醒，把我做错的地方和原文分开。',ctx,idx)
        self.assertEqual(save('我复述一遍，只要电压一样，就不用看电阻了。'),[dict(kind='single_factor',term='电压')])
        self.assertFalse(save('他说只要电压一样，就不用看电阻了。'))
        self.assertFalse(save('我并非说只要电压一样，就不用看电阻了。'))
        self.assertFalse(save('只要姓名一样，就不用看别的了。'))

    def test_one_distinct_definition_with_multiple_selected_sources(self):
        from localmm_rag.study_task import labelled_rules
        rows={ref:dict(book_ref=ref,content_type='text',pdf_page_start=4,pdf_page_end=4,
                  semantic_text=text) for ref,text in [('A','RR——输入电阻，单位为欧姆。'),('B','另一卷只给出示意图。')]}
        def run():
            r=dict(original_order=['B','A'],selected_ids=['B'])
            labelled_rules(r,{'A':{},'B':{}},rows,'输入电阻怎么认？读一个值够用吗？',[])
            return r.get('label_rule')
        self.assertEqual(run()['chunk_id'],'A')
        rows['B']['semantic_text']='R——输入电阻，单位为千欧。'
        self.assertFalse(run())
