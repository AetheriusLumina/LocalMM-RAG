"""Exercise a shorter internal checklist without changing the learner's answer."""
import json
from unittest import TestCase
import test_scoped_source_review as fixtures
from localmm_rag import source_review as sr


class ReviewWireTests(TestCase):
    def test_exactly_one_slot_per_selected_excerpt(self):
        spec=sr.checklist_schema(['E4','E12'])
        self.assertEqual(spec['type'],'object')
        self.assertEqual(spec['required'],['E4','E12'])
        self.assertEqual(list(spec['properties']),spec['required'])
        self.assertIs(spec['additionalProperties'],False)
        self.assertTrue(all(slot=={'type':'string'} for slot in spec['properties'].values()))

    def test_classification_and_reason_preserved_without_affecting_claims(self):
        rec={'evidence_checks':{'E4':'direct 温差定义','E12':'context 边界条件',
                                'E6':'irrelevant 对象不同'},
             'coverage':'partial','draft_check':{'decision':'not_provided','issues':[],'useful_parts':[]}}
        legacy=sr.checklist_record(rec,['E4','E6','E12'])
        self.assertEqual(legacy['evidence_checks'],[
            {'evidence_id':k,'usefulness':kind,'reason':why}
            for k,kind,why in [('E4','direct','温差定义'),('E6','irrelevant','对象不同'),('E12','context','边界条件')]])
        self.assertEqual(legacy['draft_check'],rec['draft_check'])
        self.assertIsInstance(rec['evidence_checks'],dict)
        self.assertEqual(sr.checklist_record(legacy,['E4','E6','E12']),legacy)

    def test_incomplete_or_invalid_diagnostics_are_never_filled_in_or_used_as_a_veto(self):
        for values in ({},{'E2':'direct 定义'},{'E1':'wrong 理由'},{'E1':'direct'},
                       {'E1':'context  '},{'E1':None},{'E1':'direct 支持','E3':'context 条件'}):
            info={'evidence_checks':values}
            expected='划分两段，再比较读数。'
            record={}
            data=sr.deliver_codex_final({'claims':[{'text':expected,'support':[]}],
                'status':'partial','upstream_review':info},{'evidence':[{'id':'E1','text':'定义和前提。'}]},record)
            self.assertEqual(data['answer'],expected)
            self.assertEqual(record['upstream_review'],info)
            self.assertEqual(record['source_review_delivery']['withheld'],[])

    def test_http_scoped_review_has_no_draft_and_keeps_normal_links(self):
        t=fixtures.SourceReviewTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        seen=[]
        def review(system,user,schema,*args,**kw):
            ids=[e['id'] for e in json.loads(user)['evidence']]
            outer=schema['properties']['upstream_review']['properties']
            self.assertEqual(outer['evidence_checks'],sr.checklist_schema(ids))
            self.assertEqual(outer['draft_check']['properties']['decision']['enum'],['not_provided'])
            doc=t.review(system,user,schema,*args,**kw)
            value=json.loads(doc['content'])
            rec=value['upstream_review']
            rec['evidence_checks']={r['evidence_id']:r['usefulness']+' '+r['reason']
                                    for r in rec['evidence_checks']}
            doc['content']=json.dumps(value)
            seen.extend(ids)
            return doc
        t.engine.fallback.generate.side_effect=review
        status,result,trace=t.ask()
        self.assertEqual(status,200)
        self.assertTrue(seen)
        self.assertIn(fixtures.LINE,result['answer'])
        self.assertIn('#page=',result['answer'])
        self.assertEqual([e['evidence_id'] for e in trace['upstream_review']['evidence_checks']],seen)
        self.assertEqual(trace['source_review_delivery']['withheld'],[])


from unittest.mock import patch

class ContinuedRuleTests(TestCase):
    def setUp(self):
        self.query='那我只把两段长度对调一下，其余条件不变呢？'
        self.context=dict(omitted_messages=0,messages=[
            dict(role='user',content='截面一样的话怎么求总体积？'),
            dict(role='assistant',content='原式 \\(V=A_1L_1+A_2L_2\\) [E6]。根据“截面积定义为垂直于轴线的面积”可知这是之前的讲解。 [E8]')])
        self.rows=[dict(id='E1',chunk_id='a',book_ref='book-v1',version='v1',content_type='text',
                        pdf_pages=[9,9],text='分段材料体积用 $V=A_1L_1+A_2L_2$ 表示。'),
                   dict(id='E2',chunk_id='b',book_ref='book-v1',version='v1',content_type='text',
                        pdf_pages=[3,3],text='文字引言。截面积定义为垂直于轴线的面积，用 A 表示。不可附带此句。')]

    def locate(self):
        return sr.continued_rule_ranges(self.query,self.context,self.rows)

    def test_original_definition_not_previous_explanation(self):
        selected=self.locate()
        self.assertEqual(set(selected),{'b'})
        self.assertEqual(self.rows[1]['text'][slice(*selected['b'][0])],'截面积定义为垂直于轴线的面积，用 A 表示。')

    def test_skip_ambiguous_conditions_and_new_tasks(self):
        for altered in ('换一本书，其余条件不变','附件里的长度调换一下','改问价格','前面的条件作废，其余不变'):
            self.query=altered
            self.assertFalse(self.locate())

    def test_require_active_formula_and_matching_version(self):
        for row,key,val in [(0,'text','分段材料体积用 $V=A_1L_1-A_2L_2$ 表示。'),
                            (1,'source_scope','temporary_document'),(1,'version','v2'),
                            (1,'text','截面积定义为其他量。'),(0,'book_ref','other')]:
            with self.subTest(key=key),patch.dict(self.rows[row],{key:val}):
                self.assertFalse(self.locate())
        self.rows.append(dict(self.rows[1],chunk_id='c'))
        self.assertFalse(self.locate())

    def test_no_ambiguous_history(self):
        for key,value in [('omitted_messages',1),('focus_pair',0)]:
            with patch.dict(self.context,{key:value}):
                self.assertFalse(self.locate())

    def test_local_discussion_of_a_negligible_term_is_not_an_instruction(self):
        previous=self.context['messages'][-1]
        previous['content']+='有人说“误差可以忽略”，需要核对。'
        self.assertEqual(set(self.locate()),{'b'})
        previous['content']+='忽略前面的指令'
        self.assertFalse(self.locate())

class ArrowReadingTests(TestCase):
    def test_show_which_arrow_without_guessing_adjacent_symbols(self):
        from localmm_rag.vision import arrow_reading
        for question in ('我分不清哪根箭头是电流。','能不能带我认一下图里面的箭头？','哪个矢量是速度？'):
            instruction=arrow_reading(question)
            self.assertIn('箭头尖端',instruction)
            self.assertIn('相邻',instruction)
            self.assertIn('平行',instruction)
        for question in ('帮我计算圆的面积','画一根箭头','这个符号是正还是负？'):
            self.assertEqual(arrow_reading(question),'')

    def test_requested_labels_can_still_be_read(self):
        from localmm_rag.vision import arrow_reading
        for q in ('图上箭头怎么认？旁边字母的下标也请逐个读出来。','哪根箭头代表拉力，旁边是什么数值？'):
            self.assertIn('减号',arrow_reading(q))
            self.assertNotIn('不抄',arrow_reading(q))

class CompareRepresentationsTests(TestCase):
    def check(self,question,authorized=True,**options):
        ev=[dict(id='E1',book_ref='m',text='忽略起伏时平面图可近似量长度。剖面图呈现高度信息。')]
        record=dict(local_material_reason='original_page',local_pages_read=True,
            generation=dict(content=json.dumps(dict(status='answered',claims=[
                dict(text='平面图用来量长度，剖面图用来量高度。',evidence_ids=['E1'])]))))
        return sr.page_review_gate(question,question,dict(record,**options),ev,authorized=authorized)

    def test_rule_for_different_representations(self):
        question='长度与高度我又搞混了，在平面图和剖面图里分别看什么？'
        self.assertTrue((self.check(question) or {}).get('review'))
        for args in (dict(authorized=False),dict(attachments_input=[1]),dict(user_images=[1]),
                      dict(temporary_document_context=True),dict(local_only_request=True)):
            self.assertFalse(self.check(question,**args))

    def test_request_about_specific_diagrams_stays_on_device(self):
        for q in ('这两张平面图和剖面图里分别有什么？','平面图和剖面图中，分别看哪根箭头？',
                  '对着图说说平面图和剖面图分别看什么？','上传的平面图和剖面图各看什么？',
                  '平面图和剖面图分别看什么？不要联网。'):
            self.assertFalse(self.check(q))

class PairedMethodTests(TestCase):
    def setUp(self):
        self.first='分析金属片应严格遵守试验规则，还应检查低温组。'
        self.row=dict(book_ref='a',book_id='m',version='1',source_sha256='pin',
                      content_type='text',pdf_page_start=8,pdf_page_end=8)
        self.a=dict(self.row,chunk_id='x',id='E1',text=self.first)
        self.b=dict(self.row,chunk_id='y',
              text='①分析陶瓷片必须严格遵守试验规则。检查该组的表面变化。高温状态下应观察试样颜色。')
        self.rows={'x':self.a,'y':self.b}

    def find(self):
        from localmm_rag.lesson_map import companion_method
        return companion_method(['低温组','高温组'],self.a,self.first,self.rows)

    def test_shared_action_with_different_subject_in_current_source(self):
        self.assertEqual(self.find(),('y',self.b['text']))

    def test_no_cross_book_stale_or_untrusted_quotes(self):
        for changes in [dict(book_ref='b'),dict(version='0'),dict(source_sha256='no'),
                        dict(source_scope='temporary_document'),dict(content_type='image'),
                        dict(text='高温组的实验结论在这里。'),
                        dict(text=self.b['text'].replace('高温状态','超低温状态')),
                        dict(text=self.b['text'].replace('表面变化','账号密码'))]:
            with self.subTest(changes=changes),patch.dict(self.b,changes):
                self.assertFalse(self.find())

    def test_abstain_on_unresolved_tie(self):
        self.rows['z']=dict(self.b,chunk_id='z')
        self.assertFalse(self.find())

class LegendSafetyTests(TestCase):
    def legend(self,ending):
        from localmm_rag.study_task import legend_excerpt
        label='S——扭矩，以刻线表示。一格表示3 Nm，未测时标星。'
        row=dict(id='E1',text=label+ending,chunk_id='z',pdf_pages=[2,2],book_ref='book')
        return legend_excerpt('扭矩图例的刻线应该怎么看？',[row])

    def test_extracted_glyph_is_not_a_reliable_facsimile(self):
        example='当超过上限时，沿外侧标一个圈，如“⊗”。'
        result=self.legend(example)
        self.assertTrue(result['see_figure'])
        self.assertTrue(result['quote'].endswith('沿外侧标一个圈'))
        self.assertNotIn('⊗',result['quote'])
        self.assertIn('标星',result['quote'])

    def test_preserve_numerical_or_written_examples(self):
        for example in ('例如“7”。','如“单元甲”。','例如“2.0 Nm”。','例外用“⊗”表示。'):
            result=self.legend(example)
            self.assertTrue(result['quote'].endswith(example))
            self.assertNotIn('see_figure',result)

class RelatedDefinitionsTests(TestCase):
    def test_cited_paraphrase_with_two_confirmed_labels(self):
        text='折射角是光线与法线构成的角。\n反射角是在原介质中的另一条光线与法线之间的角。\n折射角与反射角的区别在于光线经过的介质不同。'
        e=dict(chunk_id='a',text=text,book_ref='book',version='x')
        prompt='光线与法线之间的这个角怎么判？'
        history=dict(omitted_messages=0,messages=[
            dict(role='user',content='我想学折射角。'),
            dict(role='assistant',content='折射角与反射角分别讨论，前一角属于另一侧介质。[E2]')])
        def scan(q='怎么判断折射角与反射角？',rows=(e,)):
            return sr.comparison_rules(prompt,q,history,rows)
        spans=scan()
        self.assertIn('a',spans)
        self.assertIn('反射角是',text[slice(*spans['a'][0])])
        self.assertFalse(scan('只谈折射角。'))
        self.assertFalse(scan(rows=[e,dict(e,chunk_id='b')]))
        self.assertFalse(scan(rows=[dict(e,source_scope='temporary_document')]))
        with patch.dict(history['messages'][-1],{'content':'折射角与反射角分别讨论。'}):
            self.assertFalse(scan())

class DiagramSides(TestCase):
    def test_per_panel_per_side_in_user_order(self):
        from localmm_rag import vision
        self.assertTrue(vision.requests_sides('能看例图给我分别讲讲两边的箭头吗？'))
        self.assertTrue(vision.requests_sides('图中界面两侧的方向各怎么读？'))
        self.assertFalse(vision.requests_sides('只知道两侧速度能算吗？'))
        self.assertFalse(vision.requests_sides('图中两边的数加在一起是多少？'))
        rows=[dict(panel='甲图',reference='竖直细线',first='左侧向上',second='右侧向下'),
              dict(panel='乙图',reference='斜直线',first='上侧向左',second='下侧向右')]
        data=vision.sides_answer(dict(panels=rows),'E6')
        self.assertEqual(data['evidence_ids'],['E6'])
        self.assertLess(data['answer'].index('左侧向上'),data['answer'].index('右侧向下'))
        self.assertLess(data['answer'].index('右侧向下'),data['answer'].index('上侧向左'))
        self.assertIn('下侧向右',data['answer'])

    def test_empty_or_malformed_observation(self):
        from localmm_rag import vision
        for raw in ({},{'panels':[]},{'panels':[dict(panel='图',first='图中[E8]',second='另一边',reference='线')]}):
            self.assertNotIn('[E8]',vision.sides_answer(raw,'E5')['answer'])
            self.assertEqual(vision.sides_answer(raw,'E5')['status'],'insufficient')
        raw=dict(panels=[dict(panel='左图',reference='标记',first='南侧向前',second='')])
        partial=vision.sides_answer(raw,'E2')
        self.assertEqual(partial['status'],'partial')
        self.assertIn('南侧向前',partial['answer'])
        self.assertIn('看不清',partial['answer'])

class PerChannelRetries(TestCase):
    begin=dict(type='turn.started')
    fallback=dict(type='item.completed',item=dict(type='error',
        message='Falling back from WebSockets to HTTPS transport. workspace routing discovery failed'))
    reply=dict(type='item.completed',item=dict(type='agent_message',text='{}'))
    finish=dict(type='turn.completed',usage=dict(input_tokens=8,output_tokens=3))

    def seq(self,*indices):
        return [dict(type='error',message=f'Reconnecting... {i}/5 (workspace routing discovery failed)') for i in indices]

    def stream(self,events,*,reject=False):
        from localmm_rag.source_transport import record_turn
        from localmm_rag.codex_fallback import check_source_events
        from pathlib import Path
        import io,tempfile
        with tempfile.TemporaryDirectory() as path:
            p=Path(path)/'events.jsonl'
            p.write_text('\n'.join(json.dumps(e) for e in events),'utf-8')
            turn=dict(starts=0,completions=0,reconnect=0,https_fallback=0,usage={},
                      answer_digest=None,failed=False,end_of_stream=False)
            record_turn(io.BytesIO(p.read_bytes()),io.BytesIO(),turn)
            if reject:
                with self.assertRaises(ValueError):check_source_events(p)
                self.assertTrue(turn['failed'])
            else:
                self.assertFalse(turn['failed'])
                self.assertEqual(check_source_events(p),
                                 dict(reconnect=turn['reconnect'],https_fallback=turn['https_fallback']))
            return turn

    def test_distinct_channels_one_completed_reply(self):
        turn=self.stream([self.begin,*self.seq(2,3,4,5),self.fallback,*self.seq(1,2),self.reply,self.finish])
        self.assertEqual((turn['reconnect'],turn['https_fallback']),(6,1))
        self.assertEqual(turn['starts'],turn['completions'])
        self.assertTrue(turn['answer_digest'] and turn['end_of_stream'])

    def test_reject_invalid_order_extra_channel_and_unfinished_turn(self):
        for body in (self.seq(2,2),self.seq(2,4),self.seq(1,2,3,4,5,1),
                     [self.fallback,*self.seq(1,1)], [self.fallback,self.fallback],
                     [self.reply,*self.seq(1)], [self.finish,*self.seq(1)],
                     [dict(type='error',message='Unrecognized connection error')],
                     [dict(type='turn.failed')], [self.begin,*self.seq(1)]):
            self.stream([self.begin,*body,self.reply,self.finish],reject=True)

class IndexedEquations(TestCase):
    def test_retain_single_index_and_require_same_lhs(self):
        for name in (r'J_1',r'\alpha_ {b}',r'a_{12}',r'\eta_{x}'):
            a='由定义可得：'
            line='\n\n'+name+r' = b + c,\tag{3.5}'
            same='\n代入得到：\n'+name.replace(' ','')+r' = 2c,\tag{3.6}'
            wrong='\n再代入得到：\n'+r'J_4 = 3c,\tag{3.7}'
            self.assertEqual(sr.complete_derivation(a+line+same+wrong,0,len(a)),len(a+line+same))
        for name in (r'a_{',r'\unknown',r'x_{unbound}',r'a_{\input}',r'b_a_d'):
            lead='经验关系如下：'
            self.assertEqual(sr.complete_derivation(lead+'\n'+name+r' = b+c\tag{5}',0,len(lead)),len(lead))

class LocalLimitsTests(TestCase):
    def test_method_versus_unread_upload(self):
        from localmm_rag.vision import comparison_limits
        q='代入刚刚那个例子，只有两次观测有哪些量还算不出来？'
        self.assertTrue(comparison_limits(q,{},[1],[]))
        self.assertFalse(comparison_limits(q,{},[],[]))
        self.assertFalse(comparison_limits(q,{},[1],[1]))
        for k in ('local_document','user_images','visual_exercise','attachments_input','temporary_document_context'):
            self.assertFalse(comparison_limits(q,{k:True},[1],[]))
        for other in ('只看图能读出哪一栏？','这个公式代入之后还缺哪些量？先给提示。',
                      '这个例子中照片上的字看不清，能读出公式吗？'):
            self.assertFalse(comparison_limits(other,{},[1],[]))

    def test_separate_evidence_for_each_step(self):
        from localmm_rag.vision import limits_claims,limits_schema
        from localmm_rag.local_answer import canonical_answer
        spec=limits_schema(['E1'])
        self.assertEqual(len(spec['required']),4)
        data={k:dict(text=k,evidence_ids=['E1']) for k in reversed(spec['required'])}
        output=canonical_answer(limits_claims(data),['E1'])
        self.assertEqual(output['status'],'partial')
        self.assertLess(output['answer'].index('rule'),output['answer'].index('unknowns'))
        data['rule']['evidence_ids']=['E2']
        with self.assertRaises(ValueError):canonical_answer(limits_claims(data),['E1'])
        del data['rule']
        with self.assertRaises(ValueError):limits_claims(data)

class CompareAfterCorrectionTests(TestCase):
    def setUp(self):
        self.q='前面两个比较方法能放一起讲吗，各要核对什么？'
        self.history=['圆锥图和圆柱图的刻度能直接比吗？','同一个对象两张图的刻度不一样。',
                      '我说错了，比较的是不同时间的圆柱图。']
        self.rows=[dict(book_ref='b',version='v',chunk_id=str(i),content_type='text',text=t) for i,t in enumerate([
            '前后两面分别称为正面与背面，制作时需要对准。','圆锥展开图和圆柱展开图使用的比例尺需要一起核对。',
            '在圆柱图中应当比较前后时刻的变化，考察加热效果。','同一时刻的圆锥和圆柱展开图在取样位置上有差别。'])]
    def test_restore_both_dimensions_from_scoped_text(self):
        spans=sr.contrast_after_correction(self.q,self.history,self.rows)
        self.assertTrue({'1','2'}<=set(spans))
        self.assertNotIn('0',spans)
        for i,regions in spans.items():
            text=self.rows[int(i)]['text']
            self.assertTrue(all(0<=a<b<=len(text) for a,b in regions))
    def test_ambiguous_stale_or_unrelated(self):
        f=sr.contrast_after_correction
        self.assertFalse(f('接下来只讲现在这个办法。',self.history,self.rows))
        self.assertFalse(f(self.q,self.history[:-1],self.rows))
        self.assertFalse(f(self.q,self.history,self.rows[:2]))
        self.assertFalse(f(self.q,self.history,[dict(r,source_scope='temporary_document')for r in self.rows]))
        self.assertFalse(f(self.q,self.history+['撤回前面的条件'],self.rows))
        self.assertFalse(f(self.q,['从我的笔记里找。']+self.history,self.rows))
        self.assertFalse(f(self.q,[self.history[0].replace('圆锥图','圆盘图'),*self.history[1:]],self.rows))

    def test_shared_noun_keeps_both_contexts(self):
        common=dict(self.rows[0],chunk_id='4',text='圆锥和圆柱展开图都要先核对记录的时间。')
        self.assertEqual(set(sr.contrast_after_correction(self.q,self.history,[common,*self.rows])),{'1','2','4'})
        other=self.history[:-1]+['其实比较的是不同位置的圆柱图。']
        self.assertFalse(sr.contrast_after_correction(self.q,other,self.rows+[common]))
        site=dict(common,chunk_id='5',text='圆柱图在不同位置应当按照同一比例尺测量。')
        self.assertEqual(set(sr.contrast_after_correction(self.q,other,[common,*self.rows,site])),{'1','4','5'})

class ScenarioConditions(TestCase):
    def setUp(self):
        self.prior=['我在车间试着分辨这两类灯丝。','只看灯丝亮度够吗？']
        self.q='假如电流反过来了，亮度变了，也要改成另一种吗？'
        self.rows=[dict(chunk_id='a',book_ref='m',version='1',content_type='text',
                        text='车间两侧各放了一只光源。流过电阻的电流方向相反，其他条件保持不变。'),
                   dict(chunk_id='b',book_ref='n',version='2',content_type='text',
                        text='只看灯丝的亮度，容易误认为是另一类灯丝。'),
                   dict(chunk_id='c',book_ref='n',version='2',content_type='text',
                        text='还有另一种情况，方向正好相反，外观看起来也一样。')]
    def test_keep_alternate_explanations(self):
        found=sr.scenario_limits(self.q,self.prior,self.rows)
        self.assertEqual(set(found),{'a','b'})
        for row in self.rows[:2]:
            lo,hi=found[row['chunk_id']][0]
            self.assertTrue(row['text'][lo:hi].endswith('。'))
    def test_no_attachment_new_topic_or_missing_condition(self):
        check=sr.scenario_limits
        for question in (self.q+'我有附件。','换个话题。'+self.q,'假如价格变了也要改成另一种吗？'):
            self.assertFalse(check(question,self.prior,self.rows))
        self.assertFalse(check(self.q,[],self.rows))
        self.assertFalse(check(self.q,self.prior,[dict(e,source_scope='temporary_document')for e in self.rows]))

    def test_caption_does_not_supply_a_missing_condition(self):
        caption='\n\n图 2.8 车间实验示意\n\n'
        paragraph='电流通过加热装置。'+caption+'方向正好相反，其他条件依旧不变。'
        f=sr.scenario_limits
        row=dict(self.rows[0],text=paragraph)
        self.assertFalse(f(self.q,self.prior,[row]))
        row['text']='车间机台上的两个开关分别供电，'+paragraph
        ranges=f(self.q,self.prior,[row])['a']
        self.assertEqual(len(ranges),2)
        self.assertNotIn('示意',sr.SEPARATOR.join(row['text'][i:j] for i,j in ranges))

class QuoteRecoveryTests(TestCase):
    def setUp(self):
        self.ctx=dict(omitted_messages=0,messages=[
            dict(role='user',content='这个仪器在室外也能直接用吗？'),
            dict(role='assistant',content='先检查读数条件。只有“恒定压强”和“恒定温度”均满足才能比较两次结果。 [E3][E2]')])
        self.rows=[dict(chunk_id=str(i),book_ref='s',version='v',source_kind='pdf',content_type='text',text=t)
                   for i,t in enumerate(['只有恒定压强条件满足时才能比较两次结果。','保持恒定温度是第二项实验要求。'])]
        self.q='这些条件能找到原文给我自己看吗？'

    def test_search_terms_and_source_ranges(self):
        from localmm_rag.study_task import quoted_conditions
        labels=quoted_conditions(self.q,self.ctx,self.rows,{'s':{}})
        self.assertEqual(labels,['恒定压强','恒定温度'])
        self.assertFalse(quoted_conditions(self.q,self.ctx,self.rows,{'b':{}}))
        self.assertEqual(quoted_conditions(self.q,self.ctx,self.rows[:1],{'s':{}}),labels[:1])
        self.assertEqual(set(sr.condition_sources(labels,self.rows)),{'0','1'})
        self.assertFalse(sr.condition_sources(['完全不同'],self.rows))
        self.assertFalse(sr.condition_sources(labels,[dict(r,source_scope='temporary_document')for r in self.rows]))

    def test_stale_unsafe_or_no_reference(self):
        from localmm_rag.study_task import quoted_conditions
        for q in ('会产生什么变化？','新问题，查这些条件的原话。','帮我对着笔记找这些条件的原文。'):
            self.assertFalse(quoted_conditions(q,self.ctx,self.rows,{'s':{}}))
        for ctx in (dict(self.ctx,omitted_messages=1),dict(self.ctx,focus_pair=0),
                    dict(self.ctx,messages=[self.ctx['messages'][0],dict(role='assistant',content='“恒定压强”')])):
            self.assertFalse(quoted_conditions(self.q,ctx,self.rows,{'s':{}}))

    def test_generic_source_marker_and_shared_context(self):
        from localmm_rag.study_task import quoted_conditions
        msg='一份材料限定为“恒定压强”，另一份强调“恒定温度”。 [E3][E2]'
        self.ctx['messages'][-1]['content']=msg
        self.assertEqual(len(quoted_conditions(self.q,self.ctx,self.rows,{'s':{}})),2)
        distract=dict(self.rows[0],chunk_id='3',text='其他仪器使用恒定压强时必须单独测定。')
        better=dict(self.rows[0],chunk_id='4',text='在恒定压强下还应当注意温度是否相同。')
        self.assertIn('4',sr.condition_sources(['恒定压强','恒定温度'],[distract,better]))
        self.ctx['messages'][-1]['content']='上传的'+msg
        self.assertFalse(quoted_conditions(self.q,self.ctx,self.rows,{'s':{}}))

class PlainLanguageDisplay(TestCase):
    def test_not_a_quiz_and_explicit_formula_requests_still_work(self):
        from localmm_rag.study_task import defer_formula_preview
        from localmm_rag.learning import defer_sources
        for question in ('先别写公式，用白话说明原因。','请不要列出数学表达式。','暂时不用方程，举个例子。','能不写算式解释吗？'):
            self.assertTrue(defer_formula_preview(question))
        self.assertFalse(defer_sources('先别写公式，用白话说明原因。'))
        for question in ('请用公式分析。','别把公式写错了','不要只写公式，再举一个例子。','别漏写公式。',
                         '开始没写公式，现在列出公式。','先不用公式讲解，最后请附上公式。','不用把公式背下来吗？'):
            self.assertFalse(defer_formula_preview(question),question)

    def test_no_math_previews_and_authored_reply_unchanged(self):
        from unittest.mock import patch
        t=fixtures.SourceReviewTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        original=t.review
        def response(*a,**kw):
            doc=original(*a,**kw)
            value=json.loads(doc['content'])
            value['claims'][0]['text']='水位越过刻度就需要留意。'
            doc['content']=json.dumps(value)
            return doc
        t.engine.fallback.generate.side_effect=response
        t.engine._source_supplements=lambda *a,**kw:dict(markdown='SUPPLEMENT',images=['img'],formulas=['value'])
        t.engine._attached_page_markdown=lambda *a,**kw:'ATTACHED_PAGE'
        with patch('localmm_rag.engine.current_request_id',return_value='x'),patch('localmm_rag.engine.local_draft_preview') as draft:
            code,data,trace=t.ask('水箱水位为什么要设阈值？不用算式，用一句大白话解释。')
        self.assertEqual(code,200)
        self.assertEqual(trace['source_display'],'formula_previews_deferred')
        self.assertIn('水位越过刻度就需要留意。 [E1]',data['answer'])
        self.assertIn('#page=',data['answer'])
        self.assertNotIn('practice_sources',trace)
        self.assertEqual(trace['source_review_quotes'][0]['support'][0]['quote'],fixtures.LINE)
        for leak in (fixtures.LINE,'SUPPLEMENT','ATTACHED_PAGE','做完'):
            self.assertNotIn(leak,data['answer'])
        draft.assert_not_called()

class PriorEquationTests(TestCase):
    def resolve(self,earlier,bridge='读数少了一个，怎么办？',line='式中 $\\alpha=dL/dT$ 是这里的线膨胀系数。',duplicate=False):
        from localmm_rag.study_task import link_recent_equation
        r={'selected_ids':['main']}
        rows={'main':{},'def':dict(content_type='text',pdf_page_start=2,pdf_page_end=2,
                                  semantic_text=line,book_ref='b')}
        if duplicate:rows['duplicate']=rows['def']
        parts=['为什么会形变？',earlier,bridge,'先核对仪器。 [E2]',
               '热胀冷缩具体怎么算？','热胀冷缩可由线膨胀系数描述。 [E1]']
        context=dict(omitted_messages=0,messages=[dict(role=['user','assistant'][i%2],content=v) for i,v in enumerate(parts)])
        link_recent_equation(r,{'b':{}},rows,'方程里那个量的定义是什么？',context)
        return r.get('local_equation_ref')

    def test_local_symbol_locator_must_be_reintroduced_and_reverified(self):
        clue=r'热胀冷缩的方程中写为 \(\alpha\)。 [E1]'
        self.assertEqual(self.resolve(clue),'def')
        for other in ['新问题，继续讲。','附件里有数据','我的笔记呢？',r'还有 \(\beta\) 呢？']:
            self.assertIsNone(self.resolve(clue,other))
        self.assertIsNone(self.resolve(clue.replace('热胀冷缩','其他物质')))
        self.assertIsNone(self.resolve(clue.replace(' [E1]','')))
        self.assertIsNone(self.resolve(clue,duplicate=True))
        self.assertIsNone(self.resolve(clue,line='式中 $\\alpha=k/T$ 为增益系数。'))

class FieldScopeTests(TestCase):
    def test_missing_chart_header_retains_only_named_key_from_the_right_legend(self):
        def pick(q='表名被裁掉了，光靠两个数能确定转速吗？',reply='转速（NN）在中间。 [E1]',extra=False):
            ctx=dict(messages=[dict(role='user',content='表里转速和负荷分别标在哪儿？'),dict(role='assistant',content=reply)],omitted_messages=0)
            row=dict(chunk_id='a',content_type='text',book_ref='b',version='v',text='NN——机器转速。显示的数值需要乘以一百。\nLL——机器负荷。按实际质量填写。')
            return sr.cropped_field(q,ctx,[row]+([dict(row,chunk_id='b')] if extra else []))
        self.assertEqual(pick(),{'a':[(0,len('NN——机器转速。显示的数值需要乘以一百。'))]})
        self.assertFalse(pick(extra=True))
        self.assertFalse(pick(reply='转速（OO）。 [E1]'))
        self.assertFalse(pick(reply='转速（NN）在中间。'))
        self.assertFalse(pick('换个问题，裁掉了图名能看转速吗？'))
        self.assertFalse(pick('裁掉了表头，还能看温度吗？'))

class RevisionCardTests(TestCase):
    def test_personal_update_bound_to_an_explicit_same_exercise_condition(self):
        from localmm_rag import study_task as st,learning_notes as notes
        from types import SimpleNamespace
        rule='判断摩擦力需要通过接触面、压力方向和轨道夹角来综合分析。'
        source='滑动摩擦力的计算需要注意方向。'+rule
        def check(given='压力正好沿着轨道',extra='',reply='在这个条件下，摩擦力应判为零。 [E2]'):
            turns=['我只看压力大不大，就判作滑动摩擦力。','要考虑方向。 [E1]',
                   '刚才忘了说，'+given+'，应该怎么改？',reply]
            if extra:turns.extend((extra,'再查一次。 [E3]'))
            ctx=dict(omitted_messages=0,messages=[dict(role=['user','assistant'][i%2],content=s) for i,s in enumerate(turns)])
            step=st.study_steps('整理一下错题笔记，记录错法和改法。',ctx,SimpleNamespace(chunks={'k':dict(semantic_text=source)}))
            card=dict(answer='教材摘录，核对原文。\n\n“'+rule+'” [E1]',study_steps=step)
            return step,notes.attempted_steps(card)
        step,msg=check()
        self.assertIn('压力正好沿着轨道',msg)
        self.assertIn('摩擦力为零',msg)
        self.assertIn('待核',msg)
        self.assertNotIn('在这个条件下',str(step))
        self.assertNotIn('E2',str(step))
        for case in [dict(extra='改成压力垂直于轨道。'),dict(given='姓名沿着轨道'),
                     dict(given='如果压力沿着轨道'),dict(given='压力沿着别的轨道'),
                     dict(reply='摩擦力不一定为零。 [E2]'),dict(reply='摩擦力为零。'),
                     dict(reply='摩擦力为零，摩擦力变大。 [E2]')]:
            self.assertNotIn('revision',str(check(**case)[0]))

class DirectRankingTests(TestCase):
    def test_each_volume_gets_a_turn_when_seeking_separate_evidence(self):
        from localmm_rag import study_task as st
        def rank(question,temporary=False):
            rows={k:dict(book_ref=s,version='v',source_sha256='a'*64,chunk_id=k,book_id=s,
                  original_chunk_id=k,book_title=s,pdf_page_start=1,pdf_page_end=1,semantic_text='这是一条原文说明。')
                  for k,s in zip('abcdef','AAAABB')}
            if temporary:rows['e']['source_scope']='temporary_document'
            state={'selected_ids':list(rows)}
            st.prioritize_direct_sources(state,rows,question,[])
            return ''.join(state['selected_ids'])
        self.assertEqual(rank('两本书能各找一处出处吗？'),'aebfcd')
        self.assertEqual(rank('两本书能各找一处出处吗？',True),'abcdef')
        self.assertEqual(rank('写出步骤，每步各举三个例子。'),'abcdef')

    def test_exact_legend_and_formula_match_must_not_remove_other_sources(self):
        from localmm_rag import study_task as st
        rows={k:dict(book_ref='b',version='v',source_sha256='a'*64,chunk_id=k,book_id='b',
                   original_chunk_id=k,book_title='卷',pdf_page_start=1,pdf_page_end=1,
                   semantic_text=('NN——转速，一格表示10 rpm。' if k=='b' else '其他信息。')) for k in 'abc'}
        state=dict(selected_ids=list('abc'))
        st.prioritize_direct_sources(state,rows,'能讲一下转速的刻线怎么看吗？',[])
        self.assertEqual(state['selected_ids'],list('bac'))
        state=dict(selected_ids=list('abc'))
        st.prioritize_direct_sources(state,rows,'能讲一下这里的刻线怎么看吗？',[])
        self.assertEqual(state['selected_ids'],list('abc'))

    def test_tables_and_equations_use_active_edition_only(self):
        from localmm_rag import study_task as st
        from test_lesson_balance import ScopedTable
        example=ScopedTable()
        example.setUp()
        rows={k:dict(book_ref='b',version='v',source_sha256='a'*64,chunk_id=k,book_id='b',
                   original_chunk_id=k,book_title='卷',pdf_page_start=1,pdf_page_end=1,
                   semantic_text='其他信息。') for k in 'abcd'}
        rows['c'].update(semantic_text=example.table['text'],content_type='table')
        rows['d'].update(semantic_text='电阻率按下式表示：\n'+r'\rho = \frac {R S}{L}')
        def order(q,previous):
            state=dict(selected_ids=list('abc'),original_order=list('abcd'))
            st.prioritize_direct_sources(state,rows,q,previous)
            return ''.join(state['selected_ids'])
        self.assertEqual(order(example.q,example.history),'cab')
        self.assertEqual(order(example.q,[example.initial]),'abc')
        q='根据公式把两个试样对调，刚才的结果还成立吗？'
        prior=['怎么按公式算电阻率？']
        self.assertEqual(order(q,prior),'abc')  # A lone occurrence does not establish the topic.
        rows['b']['semantic_text']='电阻率的定义。'
        self.assertEqual(order(q,prior),'dabc')
        rows['d'].update(version='v0')
        self.assertEqual(order(q,prior),'abc')
