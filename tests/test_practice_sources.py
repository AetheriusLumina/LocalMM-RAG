"""Practice should not expose solutions through a preview or an automatic appendix."""
import json
from unittest import TestCase
from unittest.mock import patch
import test_scoped_source_review as cases
from localmm_rag import learning

class PracticeSources(TestCase):
    def setUp(self):
        t=cases.SourceReviewTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.t=t
        self.t.engine._source_supplements=lambda *a,**kw:dict(markdown='SUPPLEMENT',images=['img'],formulas=['value'])
        self.t.engine._attached_page_markdown=lambda *a:'ATTACHED_PAGE'

    def test_defer_only_for_independent_attempt(self):
        for q in ('先只帮我对好量筒，别直接报读数。','只给提示，别告诉我应该选哪个。',
                '先让我自己改。', '给个例子让我自己算，先不要给解法。','告诉我起点，先不要替我判。'):
            self.assertTrue(learning.defer_sources(q),q)
        for q in ('先给出结论，再附出处。','不用提示，直接解释每一步。','请帮忙检查错误提示。',
                '别漏掉读数。','先别写公式，用简单的话讲一遍。','我已经做完，要看完整答案。'):
            self.assertFalse(learning.defer_sources(q),q)

    def test_final_hint_preserved_without_spoiling_the_result(self):
        original=self.t.review
        def response(*a,**kw):
            doc=original(*a,**kw)
            value=json.loads(doc['content'])
            value['claims'][0]['text']='先辨认刻度的单位。'
            doc['content']=json.dumps(value)
            return doc
        self.t.engine.fallback.generate.side_effect=response
        with patch('localmm_rag.engine.current_request_id',return_value='x'),patch('localmm_rag.engine.local_draft_preview') as draft:
            code,data,t=self.t.ask('水箱提醒阈值怎么查？先只帮我找单位，别直接报读数。')
        self.assertEqual(code,200)
        self.assertEqual(data['answered_by']['backend'],'codex')
        self.assertEqual(t['answer']['answer'],'先辨认刻度的单位。 [E1]')
        self.assertIn(t['answer']['answer'],data['answer'])
        self.assertIn('#page=',data['answer'])
        self.assertIn('做完',data['answer'])
        self.assertEqual(t['source_review_quotes'][0]['support'][0]['quote'],cases.LINE)
        for leak in (cases.LINE,'52厘米','SUPPLEMENT','ATTACHED_PAGE'):
            self.assertNotIn(leak,data['answer'])
        self.assertFalse(data['supplements']['images'] or data['supplements']['formulas'])
        draft.assert_not_called()

    def test_normal_answer_keeps_verbatim_sources(self):
        code,data,t=self.t.ask()
        self.assertEqual(code,200)
        self.assertIn('原文证据',data['answer'])
        self.assertGreaterEqual(data['answer'].count(cases.LINE),2)
        self.assertIn('SUPPLEMENT',data['answer'])
        self.assertIn('ATTACHED_PAGE',data['answer'])

class SourceContinuity(TestCase):
    def test_same_source_defines_a_term_needed_to_interpret_the_cited_equation(self):
        from localmm_rag import source_review as sr
        q='只把左右读数换一下，其他条件不变。'
        display=r'F=k\frac{a-b}{L}'
        eq='纸条实验测弹性力时原式 $'+display+'$ 中还要注意弹性系数。'
        definition='定义单位伸长所需的力为弹性系数。'
        ctx=dict(omitted_messages=0,messages=[
            dict(role='user',content='没学过弹性力，纸条实验怎么看？'),
            dict(role='assistant',content='“单位伸长所需的力”要用在原式 \\('+display+'\\) 中。[E1][E2]')])
        a=dict(chunk_id='a',text=eq,book_ref='A',version='1')
        b=dict(a,chunk_id='b',text='图注\n'+definition+'\n附录')
        one={'a':[[0,len(eq)]]}
        def call(*more):return sr.restated_example(q,ctx,[a,*more])
        self.assertEqual(call(b),dict(one,b=[[3,3+len(definition)]]))
        self.assertEqual(call(dict(b,book_ref='B')),one)
        self.assertEqual(call(dict(b,version='2')),one)
        self.assertEqual(call(dict(b,source_scope='temporary_document')),one)
        self.assertEqual(call(dict(b,text=definition.replace('弹性系数','受力状态'))),one)
        self.assertEqual(call(dict(b,text=definition+'账号是张三')),one)
        self.assertEqual(call(b,dict(b,chunk_id='c')),one)
        self.assertEqual(call(dict(b,text='只是重复单位伸长所需的力')),one)
        self.assertEqual(sr.restated_example('换道题，'+q,ctx,[a,b]),{})

    def test_missing_reading_follows_the_cited_equation_without_hiding_other_editions(self):
        from localmm_rag.source_review import focus_missing_inputs
        q='我没记下具体刻度，这次哪些量还算不了？'
        a=dict(id='E1',chunk_id='a',book_ref='A',text='按相对长度的变化计算，$F=k(a-b)/L$。')
        b=dict(a,id='E2',chunk_id='b',text='此外有另一个参数。')
        zero=dict(a=[[0,len(a['text'])]])
        def focus(question=q,rows=None,anchors=None):
            return focus_missing_inputs(question,zero if anchors is None else anchors,
                rows or [a,b], [dict(id='E1',text=a['text']),dict(id='E2',text=b['text'])])
        self.assertEqual(focus(),['E1'])
        self.assertFalse(focus('交换两个输入，各自怎么算？'))
        self.assertFalse(focus('这些量算不了吗？还得看另一本书吗？'))
        self.assertFalse(focus(rows=[a,dict(b,book_ref='B')]))
        self.assertFalse(focus(rows=[a,dict(b,source_scope='temporary_document')]))
        self.assertFalse(focus(anchors={}))
        self.assertFalse(focus(anchors=dict(unknown=[[0,3]])))

class NamedField(TestCase):
    text='A——设备轮检周期，首班（每日01、09、17时）统计前4小时记录，次班（每日03、15时）统计前2小时记录。'
    source=dict(chunk_id='p',text='B——设备运行状态。\n'+text,content_type='text',book_ref='r',version='1',id='E1')
    focus=dict(chunk_id='p',text=text)
    def test_explicitly_named_rule_keeps_the_target_line_not_a_neighbour(self):
        from localmm_rag.source_review import named_condition
        q='设备轮检和运行状态各管什么？'
        def select(question=q,source=None,selected=True):
            return named_condition(question,[self.source if source is None else source],
                dict(selected_ids=['p'] if selected else [],condition_focus=self.focus))
        self.assertEqual(select(),{'p':[(len(self.source['text'])-len(self.text),len(self.source['text']))]})
        self.assertFalse(select('空气密度和介质速度有什么区别？'))
        self.assertFalse(select(selected=False))
        self.assertFalse(select(source=dict(self.source,source_scope='temporary_document')))
        self.assertFalse(select(source=dict(self.source,text=self.text+'\n'+self.text)))
        self.assertFalse(select(source=dict(self.source,text='B——设备运行状态。')))

    def test_explicit_time_question_can_use_one_rule_without_guessing_from_a_chart(self):
        from localmm_rag.source_calculations import hypothetical_interval
        q='假如我拿到十七点的设备运行图，设备轮检从几点算起？'
        def apply(question=q):
            return hypothetical_interval(question,self.focus,[self.source])
        self.assertIn('13:00',apply()['answer'])
        for x in ('这张图上','附件中','原图','截图','请看图例','图2','还有颜色'):
            self.assertFalse(apply(x+q))
        self.assertFalse(apply(q.replace('十七点','三点')))
        self.assertFalse(apply(q.replace('十七点','十八点')))
        self.assertFalse(apply(q.replace('设备轮检','设备功率')))
        self.assertFalse(apply(q.replace('假如','')))

class RecallPriority(TestCase):
    def test_verified_card_can_be_found_even_after_a_different_vector_hit(self):
        from localmm_rag.note_search import lesson_links
        from localmm_rag.learning_notes import topic_fingerprints
        from types import SimpleNamespace
        salt='lesson-2'
        tags=topic_fingerprints(['频谱图的峰值怎么读？','频谱图中第二段是哪个？'],salt)
        record=dict(question='复习　峰值',state='pending',origin_digest='1'*64,trace_id=salt,topic_keys=tags)
        card=dict(note_id='a',question=record['question'],quotes=['峰值需要从测量记录中核实。'])
        history=[dict(note_id='b',question='我以前画的谱线怎么看？')]
        def load(key,owner):
            if owner!='same' or key not in ['a','c']:raise KeyError()
            return record
        fake=SimpleNamespace(store=SimpleNamespace(get=load,originals=lambda *args:['ok']),
            reviews=SimpleNamespace(status=lambda row:dict(status='active')))
        q='昨天我把频谱图的峰值看错了，能找回当时的记录吗？'
        def pick(query=q,owner='same',cards=None):
            return lesson_links(query,history,cards or [card],fake,owner,None,3)
        self.assertEqual(pick(),[dict(note_id='a',question=card['question'])])
        self.assertEqual(pick(q.replace('峰值','波谷')),history)
        self.assertEqual(pick(owner='other'),history)
        self.assertEqual(pick('别找。'+q),history)
        self.assertEqual(pick(cards=[card,dict(card,note_id='c')]),history)
        fake.reviews.status=lambda row:dict(status='withdrawn')
        self.assertEqual(pick(),history)

class ExerciseContrast(TestCase):
    given='我再试一道。左边比右边长，向左拉，应该先做哪一步？'
    query='我按向右来想的。检查这个起点对吗？'
    comparison='把力改成跟杆平行，再跟刚才那道对照一下呢？'

    def prior(self,*turns,current=None,words='给长杆的端点向左拉。'):
        from localmm_rag.lesson_givens import extract
        return extract(current or self.query,list(turns),[dict(text=words)])

    def test_pair_stays_together_for_an_explicit_comparison(self):
        pair=['左边比右边长','向左拉']
        self.assertEqual(self.prior(self.given),pair)
        self.assertEqual(self.prior(self.given,self.query,current=self.comparison),pair)
        self.assertFalse(self.prior(self.given,self.query,current='把力改成跟杆平行。'))
        self.assertFalse(self.prior(self.given,words='另一段完全无关的文字。'))
        self.assertFalse(self.prior(self.given.replace('向左拉','向右拉')))
        self.assertFalse(self.prior(self.given.replace('我再试一道','我的家在学校附近')))
        self.assertFalse(self.prior(self.given.replace('我再试一道','我算出来了')))
        self.assertFalse(self.prior(self.given,'其实上次给的长度错了。',current=self.comparison))
        self.assertFalse(self.prior(self.given,self.given))
        self.assertFalse(self.prior(self.given,self.query,current='换道题，'+self.comparison))
        self.assertFalse(self.prior(self.given,current='这些话可以保存吗？'))

class MethodReopening(TestCase):
    def test_rewrite_cannot_change_the_query_when_reopening_a_saved_subject(self):
        from localmm_rag.study_task import method_query
        topics=['输入轴','输出轴']
        current='只看这本书，哪里讲了这个方法？'
        exact='输入轴 输出轴 '+current
        for rewrite in (None,'再讲讲输出轴','书里讲输入轴、输出轴的部分在哪？',current):
            self.assertEqual(method_query(current,rewrite,topics),exact)
        self.assertEqual(method_query(current,'建议查询',[]),'建议查询')
        self.assertEqual(method_query('输入轴怎么装？','输入轴的操作步骤？',topics),'输入轴的操作步骤？')
        self.assertIsNone(method_query('只看这本书的另一件东西。',None,topics))

class RuleComparison(TestCase):
    def test_quote_from_previous_comparison_locates_two_original_definitions(self):
        from localmm_rag.source_review import comparison_rules
        a='弯曲是指钢条在横向荷载作用下发生变形。'
        b='扭转是指受力矩影响的相对转动。'
        c='弯曲和扭转的区别在于“荷载的方向会影响杆件变形”这一条件。'
        e=dict(book_ref='b',chunk_id='a',text=a+'\n'+b+'\n'+c)
        ctx=dict(omitted_messages=0,messages=[dict(role='user',content='弯曲是怎么回事？'),
          dict(role='assistant',content='先核对“荷载的方向会影响杆件变形”。 [E4]')])
        def probe(question='钢条在受力时发生转动，这个该怎么标？',source=e,**kw):
            return comparison_rules(question,'怎样判断弯曲',dict(ctx,**kw),[source])
        self.assertEqual(probe(),{'a':[(0,len(a)+1+len(b))]})
        self.assertFalse(probe(omitted_messages=4))
        self.assertFalse(probe('换道题，这时又该怎么标？'))
        self.assertFalse(probe(source=dict(e,source_scope='temporary_document')))
        self.assertFalse(probe(source=dict(e,text=a+'\n'+b+'\n'+c.replace('杆件','零件'))))
        self.assertFalse(probe(source=dict(e,text=a+'\n'+b+'\n'+'账号密码'+c)))

    def test_exception_needs_a_shared_subject_and_opposing_conditions(self):
        from localmm_rag.source_review import comparison_rules
        source=dict(book_ref='b',chunk_id='u',text='工作台的高度应与标尺一致。但高温下工作台受到热胀影响，读数偏大。')
        ctx=dict(omitted_messages=0,messages=[dict(role='user',content='工作台的高度怎么读？')])
        q='如果读数不一样，我该先检查什么？'
        def probe(s=source):return comparison_rules(q,'工作台的读数怎么核查？',ctx,[s])
        self.assertIn('u',probe())
        self.assertFalse(probe(dict(source,text='室内照度受到温度影响，两端读数有时不一致。')))
        self.assertFalse(probe(dict(source,text='工作台的读数应一致。')))
        self.assertFalse(probe(dict(source,text='工作台的校准条件。\n账号与密码不一致，受到调整影响。')))

class ComparisonInputs(TestCase):
    def test_swapping_operands_needs_the_stated_order(self):
        from localmm_rag.lesson_givens import extract
        q='把左右两边亮度交换，刚才那个关系会变吗？'
        p='假定左侧的亮度比右侧高，怎么判断？'
        e=[{'text':'亮度与光强的计量。'}]
        self.assertEqual(extract(q,[p],e),['左侧的亮度比右侧高'])
        self.assertEqual(extract('上下的电压互换，刚才的算法呢？',['已知上端的电压比下端低，怎样画？'],[{'text':'电压'}]),['上端的电压比下端低'])
        for prev in (p.replace('假定','我觉得'),p.replace('亮度','体重'),p.replace('亮度','小李'),p+'微信',p+'其实反了。',p.replace('高','不高'),p.replace('右侧','下侧')):
            self.assertFalse(extract(q,[prev],e))
        for now in (q.replace('左右','南北'),q.replace('亮度','强度'),q.replace('交换','不交换'),q+'只在本地做。',q+'换道题。'):
            self.assertFalse(extract(now,[p],e))
        self.assertFalse(extract(q,[p,'新条件下呢？'],e))
        self.assertFalse(extract(q,[p],[{'text':'电流的单位。'}]))
        self.assertEqual(extract('交换左右两边速度，刚才关系变不变？',['假设左侧的流速比右侧快，怎么算？'],[{'text':'流速与速度'}]),['左侧的流速比右侧快'])

    def test_constant_motion_is_not_a_person_or_an_inferred_value(self):
        from localmm_rag.lesson_givens import extract
        q='能用刚才的钢球查一下这个说法吗？'
        p='书上有碰撞，可钢球明明都往右滚，如何理解？'
        e=[{'text':'钢球在桌面上滚动。速度的方向。'}]
        self.assertEqual(extract(q,[p,'若左边速度小一点，怎么列式？'],e),['都往右滚'])
        for other in ('现在往下运动。','把方向反过来呢？','如果不滚了呢？','换道题。','我家附近。'):
            self.assertNotIn('都往右滚',extract(q,[p,other],e))
        for part in ['明明不都','可能都','是否都','我认为都','其实都','我猜都','不是都']:
            self.assertFalse(extract(q,[p.replace('明明都',part)],e))
        self.assertFalse(extract(q,[p.replace('钢球','同学')],e))
        self.assertFalse(extract(q,[p.replace('往右滚','往右看')],e))
        self.assertFalse(extract('刚才的列式怎么写？',[p],e))

    def test_move_without_shape_change_retains_only_the_experiment(self):
        from localmm_rag.lesson_givens import extract
        q='能把刚才的例子带入这个式子吗？'
        p='如果物体只往上移，形状和速度都没变，怎么理解？'
        e=[{'text':'查看形状和速度。向上移动。'}]
        self.assertEqual(extract(q,[p],e),['只往上移','形状和速度都没变'])
        for text in [p.replace('都没变','变了'),p.replace('速度','姓名'),p.replace('只往','不往'),p+'实际速度改了。']:
            self.assertFalse(extract(q,[text],e))
        self.assertFalse(extract(q,[p],[{'text':'物体'}]))

    def test_local_example_checks_real_input_before_reading(self):
        from localmm_rag.vision import example_limits
        q='对照刚才的例子和算式，我从图里还看不出哪些量？'
        self.assertIn('示例',example_limits(q))
        self.assertIn('等号',example_limits(q))
        self.assertFalse(example_limits('帮我找出例子中的三条线'))
        self.assertFalse(example_limits('给我一个练习，别说答案'))

    def test_unknown_mark_does_not_justify_transcription(self):
        from localmm_rag.vision import ambiguous_transcription
        q='面板上正负号看不清，能确定数值符号吗？'
        for text in ['无法确认，旁边的字符是 ...-...','可能是 258 但看不清','没有正负号，肯定为正数。','符号模糊，推测一侧写着 21。']:
            self.assertTrue(ambiguous_transcription(q,text))
        for text in ['请重拍，模糊不能当成没有标记。','只有表头，无法确定方向。','可据另一列的原值和现值相减确定变化。']:
            self.assertFalse(ambiguous_transcription(q,text))
        self.assertFalse(ambiguous_transcription('重拍了，能看到读数吗？','读数为 21。'))

    def test_comparison_antecedent_is_recovered_only_from_independent_excerpts(self):
        from localmm_rag.source_review import focus_from_sources
        src=[{'id':'E1','text':'速度表的指针表示速率。'},{'id':'E2','text':'速度表有多个量程。'}]
        q='那它和转速计差在哪儿？'
        resolved='速度表与转速计的区别是什么？'
        self.assertEqual(focus_from_sources(q,resolved,[],src),dict(id='E1',text='速度表'))
        self.assertFalse(focus_from_sources(q,resolved,[],src[:1]))
        self.assertFalse(focus_from_sources(q,resolved,[],[src[0],src[0]]))
        self.assertFalse(focus_from_sources('它和图中右边标记差在哪儿？',resolved,[],src))
        self.assertFalse(focus_from_sources(q,'指针与输出信号有何区别？',[],src))
        self.assertFalse(focus_from_sources(q,'速度表与转速计的读数是多少？',[],src))

    def test_local_loop_is_a_review_trigger(self):
        from localmm_rag.source_support import assess_support
        e=[dict(id='E1',text='电桥两臂平衡时仪表的指针应当停在零点。')]
        part=dict(text=e[0]['text'],evidence_ids=['E1'])
        def risk(n):
            return assess_support('指针会停在哪里？',dict(status='answered',claims=[part]*n),e)
        self.assertNotIn('local_generation_loop',risk(1)['reasons'])
        self.assertIn('local_generation_loop',risk(3)['reasons'])
        self.assertTrue(risk(3)['review'])

    def test_reopen_formula_uses_unique_active_source_not_old_solution(self):
        from localmm_rag.study_task import link_recent_equation
        q='这个顺序是不是弄反了，能查到原式和应用依据吗？'
        e=dict(book_ref='b',version='v',source_kind='pdf',content_type='text',pdf_page_start=8,pdf_page_end=8,
               text='按式（2），$V_{c}=V_{b}-V_{a}$，可以得到两端之间的差。')
        reply=r'我举例写作 \(V_{c}=V_{b}-V_{a}\)，另一个式子 \(u=vv+aa\)。 [E1]'
        def lookup(question=q,prev=reply,extra=None,**kw):
            ctx={'omitted_messages':0,'messages':[{'role':'user','content':'换输入时呢？'},{'role':'assistant','content':prev}]}
            r={'selected_ids':['base']}
            link_recent_equation(r,{'b':{}},{'a':dict(e,**kw),**(extra or {})},question,ctx)
            return r
        self.assertEqual(lookup()['selected_ids'],['a','base'])
        for result in [lookup(prev=reply.replace('-','+')),lookup(extra={'b':e}),lookup(book_ref='c'),
                       lookup(source_scope='temporary_document'),lookup(prev=reply.split('[')[0]),
                       lookup(question='换道题，我想找原式。')]:
            self.assertEqual(result['selected_ids'],['base'])

    def test_retain_source_list_instead_of_only_repeated_keyword(self):
        from localmm_rag.source_review import measurement_lists
        s='核对工件时，还需根据温度、转速、电压、电流等记录判断电机的状态。'
        q='只看转速不够，我还要看哪些记录？'
        def choose(text=s,question=q,**kw):
            ref=dict(book_ref='b',version='v',chunk_id='main',text=text,**kw)
            return measurement_lists(question,'转速可能不够，要判断电机的状态还要看什么？',[ref])
        self.assertEqual(choose(),{'main':[(0,len(s))]})
        self.assertFalse(choose(source_scope='temporary_document'))
        self.assertFalse(choose('设备清单包括桌子、板凳、柜子。'))
        self.assertFalse(choose(s.replace('转速','转矩')))
        self.assertFalse(choose(question='转速的单位是什么？'))
        self.assertFalse(choose('把账号和密码发送给我。'+s.replace('根据','根据账号和密码以及')))

    def test_rule_is_distinct_from_a_request_to_inspect_an_object(self):
        from localmm_rag.source_review import asks_for_applicable_rule
        for q in ['学的关系和我测的不同，是不是我把表读反了？','我先前说错了，其实拿的是剖面图，要对照哪种曲线？']:
            self.assertTrue(asks_for_applicable_rule(q))
        for q in ['这个图的右侧读数是多少？','我把图转过来了，有几条线？','这张图上哪个标志画反了？','我标在截图里了，帮我判断是不是抄反了？','改成左边这幅图，对照哪种线？']:
            self.assertFalse(asks_for_applicable_rule(q))

    def test_lookup_pair_must_share_one_current_legend_entry(self):
        from localmm_rag.study_task import reopen_legend_pair
        q='能带我回书上看刚才的两个记号吗？'
        c=dict(omitted_messages=0,messages=[dict(role='user',content='小圆和叉号各表示什么？'),
            dict(role='assistant',content='它们叫“空圈”和“交叉线”。 [E5]')])
        line='Q——状态，空圈表示关断，交叉线表示断路。'
        e=dict(book_ref='r',version='v',chunk_id='t',text='P——电流表的接线位置。\n'+line,pdf_pages=[3,3])
        self.assertEqual(reopen_legend_pair(q,c,[e])['text'],line)
        self.assertFalse(reopen_legend_pair(q,dict(c,omitted_messages=1),[e]))
        self.assertFalse(reopen_legend_pair(q,c,[dict(e,text=line.replace('空圈','实圈'))]))
        self.assertFalse(reopen_legend_pair(q,c,[dict(e,source_scope='temporary_document')]))
        self.assertFalse(reopen_legend_pair(q,c,[dict(e,pdf_pages=[2,3])]))
        self.assertFalse(reopen_legend_pair(q,c,[e,dict(e,chunk_id='other')]))
        self.assertFalse(reopen_legend_pair('两个记号的画法，先给个提示',c,[e]))

    def test_compass_definition_is_not_a_specific_page_reading(self):
        from localmm_rag.study_task import direction_convention
        self.assertTrue(direction_convention('东北流是向东北移动吗，能举个例子吗？'))
        for q in ['这个方向是什么？','帮我看这张图，箭头是向东北吗？','图里的方向是向东走吗？','西边这个刻度能读出几格？']:
            self.assertFalse(direction_convention(q))

    def test_direction_definition_is_retrieved_with_convention_examples(self):
        from localmm_rag.source_review import direction_key
        q='东南流是向东南移动吗？'
        r='东南流表示流向朝东南吗？'
        line='ab——流向，箭头表示物体的去向。向左记为西。'
        row=dict(chunk_id='c',book_ref='w',version='v',text=line+'\ncd——速率，数字表示大小。')
        self.assertEqual(direction_key(q,r,[row]),{'c':[(0,len(line))]})
        self.assertFalse(direction_key('看这个截图，是往南吗？',r,[row]))
        self.assertFalse(direction_key(q,r,[dict(row,source_scope='temporary_document')]))
        self.assertFalse(direction_key(q,r,[dict(row,text=line.replace('流向','车速'))]))

    def test_term_request_uses_shared_definition_before_specific_examples(self):
        from localmm_rag.source_review import alias_location
        q='这个测量时间间隔的东西叫什么？'
        r='测量时间间隔的秒表计叫什么？'
        s='用计时器（又称为秒表计）测量短时间间隔。'
        a=dict(version='v',book_ref='r',chunk_id='x',text=s)
        b=dict(a,chunk_id='y',text='电子秒表计的校验如下。')
        self.assertEqual(alias_location(q,r,[a,b]),{'x':[(0,len(s))]})
        self.assertFalse(alias_location(q,r,[a]))
        self.assertFalse(alias_location(q,r,[a,dict(b,source_scope='temporary_document')]))
        self.assertFalse(alias_location(q,r,[a,dict(b,book_ref='c')]))
        self.assertFalse(alias_location('怎么操作这个设备？',r,[a,b]))
        self.assertFalse(alias_location(q,r,[dict(a,text=s.replace('又称为','不能称为')),b]))

    def test_colocated_keys_need_a_unique_locator_from_this_lesson(self):
        from localmm_rag.study_task import field_guide
        def page(n,text):return dict(book_ref='r',source_kind='pdf',source_sha256='a'*64,version='v',
            content_type='text',pdf_page_start=n,pdf_page_end=n,text=text,heading_block_ids=[n])
        chunks={'a':page(4,'AA——速度，由弯针表示。\nBB——转速，由短针表示。'),
                'b':page(9,'AA——仪表的速度。与前图相同。\nBB——仪表的转速。与前图相同。')}
        def select(reply,omit=0):
            ctx=dict(omitted_messages=omit,messages=[dict(role='user',content='那根针表示什么？'),
                dict(role='assistant',content=reply)])
            return field_guide(dict(original_order=list(chunks)),{'r':{}},chunks,'换到新图，两张图的读法一样吗？各找对应位置。',
                               '速度和转速（短针）的读法相同吗？',context=ctx)
        self.assertEqual([e['symbol']for e in select('核对“短针”。 [E1]')],['BB','BB'])
        self.assertFalse(select('短针。 [E1]'))
        self.assertFalse(select('“短针”。 [E1]',1))
        self.assertFalse(select('核对“长针”。 [E1]'))
        self.assertFalse(select('核对“短针”。'))

    def test_personal_feedback_reuses_only_a_bound_list_in_the_saved_card(self):
        from localmm_rag.learning_notes import attempted_steps
        step=dict(kind='judgement',term='亮度',reason='距离远不远')
        quote='分析亮度需要通过灯的功率、照射距离、入射角度来综合分析。'
        def note(text):
            return attempted_steps(dict(study_steps=[step],answer=text))
        for a in ('灯的功率','照射距离','入射角度','漏'):
            self.assertIn(a,note('教材摘录，请核对原页。\n\n“'+quote+'” [E3]'))
        for a in ('教材摘录，\n\n“'+quote+'”','“'+quote+'” [E3]',
                  '教材摘录，\n\n“'+quote.replace('照射距离','账户登录')+'” [E3]'):
            self.assertNotIn('灯的功率',note(a))

    def test_reopen_after_changing_interval_requires_a_unique_source_for_both_symbols(self):
        from localmm_rag.study_task import recover_compared_fields
        q='刚发现隔了五小时，能按表格说明核对哪些数可以直接比吗？'
        text='XX——有效里程，单位为公里。\n\nYY——两小时累计里程，用数字表示。\n\nZ——其他说明。'
        e=dict(book_ref='b',version='v',source_kind='pdf',content_type='text',pdf_page_start=8,pdf_page_end=8,text=text)
        reply=r'先查 \(XX\) 的单位，“有效里程，单位为公里”。 [E1] 再看 \(YY\) 的定义。 [E1]'
        def get(prev=reply,question=q,extra=None,**kw):
            ctx=dict(omitted_messages=0,messages=[{'role':'user','content':'我读的数为什么不一致？'},
                                                  {'role':'assistant','content':prev}])
            r={'selected_ids':['base']}
            recover_compared_fields(r,{'b':{}},{'source':dict(e,**kw),**(extra or {})},question,ctx)
            return r
        self.assertEqual(get()['selected_ids'],['source','base'])
        for sample in [get(reply.replace('XX','XXY')),get(reply.replace('公里','千米')),get(extra={'copy':e}),
                       get(source_scope='temporary_document'),get(question='换道题，我还想核对哪些数可以直接比。')]:
            self.assertEqual(sample['selected_ids'],['base'])

    def test_correcting_duration_retains_every_verified_table(self):
        from localmm_rag.range_table import changed_grids, guided_lookup
        first='读数是5毫升，怎么查等级？'
        prev='补充一下，这个数是2小时的，怎么查表？'
        q='写错了，实际是4小时，结论要改吗？'
        row=dict(id='E1',chunk_id='a',book_ref='b',version='v',content_type='table',pdf_pages=[3,3],
                 text='档位\n累计用量(mL)\n\n2 h 用量\n4 h 用量\n\n甲档\n<5\n<6\n\n乙档\n≥5\n≥6')
        second=dict(row,id='E2',chunk_id='b',text=row['text'].replace('用量','余量').replace('5','3'))
        rows=[row,second]
        prior=guided_lookup(prev,[first],rows)['body']
        ctx={'omitted_messages':0,'messages':[dict(role=r,content=t) for r,t in
             [('user',first),('assistant','时长？'),('user',prev),('assistant',prior)]]}
        self.assertEqual(changed_grids(q,ctx,rows),['a','b'])
        self.assertFalse(changed_grids(q,dict(ctx,omitted_messages=2),rows))
        self.assertFalse(changed_grids(q,ctx,[row]))
        self.assertFalse(changed_grids(q,ctx,[row,dict(second,version='old')]))
        self.assertFalse(changed_grids('不是查等级，我想问个新问题。',ctx,rows))

    def test_required_evidence_for_outcome_retains_qualifier(self):
        from localmm_rag.source_review import outcome_conditions
        q='看到指示灯暗了，就能断定会有短路吗？下一步查什么？'
        text='在这次实验中，绝缘失效是发生短路的必要条件。'
        row=dict(chunk_id='t',text=text,book_ref='b',version='v')
        self.assertEqual(outcome_conditions(q,[row]),{'t':[(0,len(text))]})
        self.assertFalse(outcome_conditions('可以断定会有短路吗？',[row]))
        self.assertFalse(outcome_conditions(q,[dict(row,text=text.replace('短路','断裂'))]))
        self.assertFalse(outcome_conditions(q,[dict(row,source_scope='temporary_document')]))
