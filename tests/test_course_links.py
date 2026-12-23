"""A cited condition must survive an off-topic short ranking without copying conversation text."""
import unittest
from types import SimpleNamespace
from localmm_rag import source_review as sr
import test_compact_review as fixtures


class ScopeBoundDefinition(unittest.TestCase):
    def setUp(self):
        data=fixtures.ContinuedRuleTests()
        data.setUp()
        self.rows=data.rows
        self.c=data.context
        self.q=data.query
        a,b=self.rows
        a.update(source_sha256='b'*64)
        self.source=dict(book_ref=b['book_ref'],source_sha256='b'*64,version=b['version'],
            content_type='text',pdf_page_start=3,pdf_page_end=3,book_id='x',book_title='材料学',
            original_chunk_id='raw',chunk_id='b',semantic_text=b['text'])
        self.idx=SimpleNamespace(chunks={'b':self.source})

    def locate(self):
        pool=self.rows[:1]
        spans=sr.continued_rule_ranges(self.q,self.c,pool,index=self.idx)
        return spans,pool

    def test_scope_and_hash_preserved_when_reopening_literal_definition(self):
        spans,pool=self.locate()
        self.assertEqual(set(spans),{'b'})
        self.assertEqual(len(pool),2)
        self.assertEqual(pool[1]['text'][slice(*spans['b'][0])],'截面积定义为垂直于轴线的面积，用 A 表示。')
        self.assertNotIn('id',pool[1])
        self.assertNotIn('之前的讲解',str(pool))

    def test_no_scoped_lookup_for_stale_or_ambiguous_definitions(self):
        for k,v in [('version','v0'),('source_sha256','c'*64),('source_scope','temporary_document'),('book_ref','other')]:
            self.idx.chunks={'b':dict(self.source,**{k:v})}
            self.assertEqual(self.locate(),({},self.rows[:1]))
        self.idx.chunks={'b':self.source,'c':dict(self.source,chunk_id='c')}
        self.assertEqual(self.locate(),({},self.rows[:1]))

    def test_followup_about_missing_numbers_still_needs_the_definition(self):
        self.c['messages'].extend([dict(role='user',content=self.q),dict(role='assistant',
            content='应使用原式 \\(V=A_1L_1+A_2L_2\\) 。 [E1]')])
        self.q='没有具体的读数，哪些量还算不了？'
        self.assertTrue(self.locate()[0])
        self.c['messages'][-1]['content']='换个话题。 [E3]'
        self.assertFalse(self.locate()[0])

class ArrowLocation(unittest.TestCase):
    def test_named_arrow_is_distinct_from_label_or_calculation_request(self):
        from localmm_rag import vision
        self.assertTrue(vision.arrow_key('我看不懂这张水路图，哪根箭头是回水？'))
        for q in ('读出这些箭头旁的字母符号。','哪根箭头下面标了数值？','从左到右分别经过哪些地方？','这是怎样的变化？','哪根箭头能说明两个原因？','认出哪根是入射箭头，顺便解释折射原理。'):
            self.assertFalse(vision.arrow_key(q))

    def test_page_axis_is_explicit_and_no_adjacent_labels_required(self):
        from localmm_rag import vision
        raw=dict(arrows=[dict(quantity='入射光',direction='右下'),dict(quantity='反射光',direction='右上')])
        out=vision.arrow_answer(raw,'E7')
        self.assertIn('入射光',out['answer'])
        self.assertIn('右下',out['answer'])
        self.assertIn('纸面',out['answer'])
        self.assertEqual(out['evidence_ids'],['E7'])
        for value in ['相对于光线的左边','右方[E9]','p1','向下\n','']:
            raw['arrows'][0]['direction']=value
            self.assertEqual(vision.arrow_answer(raw,'E7')['status'],'insufficient')
        self.assertEqual(vision.arrow_answer(dict(arrows=[]),'E7')['status'],'insufficient')

    def test_after_viewing_a_page_only_a_textual_explanation_can_be_reviewed(self):
        check=fixtures.CompareRepresentationsTests().check
        question='这句话我还是不懂，截面到底有什么用？'
        self.assertTrue(check(question))
        for kw in (dict(authorized=False),dict(attachments_input=[1]),dict(temporary_document_context=True),
                   dict(local_only_request=True)):
            self.assertFalse(check(question,**kw))
        self.assertFalse(check('这句话我没看懂，图上哪根箭头是传播方向？'))

class MultiSourceFollowup(unittest.TestCase):
    def test_recover_dropped_pair_locally_only_on_explicit_request(self):
        from localmm_rag.study_task import comparison_search
        keys=['纵波长','横波长','频谱图','时域图']
        q='两份资料各找一处出处，想分开看。'
        rewritten='在理论和应用章节分别找依据。'
        result=comparison_search(q,rewritten,keys)
        self.assertEqual(result,' '.join(keys)+' '+q)
        self.assertFalse(comparison_search(q,'横波长有哪些依据',keys))
        self.assertFalse(comparison_search(q,q,keys))
        self.assertFalse(comparison_search(q,rewritten,[]))
        self.assertFalse(comparison_search('请再分别解释一遍。',rewritten,keys))
        self.assertFalse(comparison_search('换个问题，两本书各给一处关于电容的依据。',rewritten,keys))

    def test_recover_only_terms_supported_by_both_active_sources(self):
        from localmm_rag import study_task as st
        question='两本书各给一个出处可以吗？'
        past=['给我讲讲折射角和入射角。']
        fragments=[dict(book_ref=b,content_type='text',semantic_text='入射角和折射角') for b in ('A','B')]
        active={'A':{},'B':{}}
        pair=st.comparison_anchors(question,past,active,fragments)
        self.assertEqual(pair,['折射角','入射角'])
        self.assertTrue(st.comparison_search(question,'请找资料。',pair))
        self.assertFalse(st.comparison_anchors(question,past,active,fragments[:1]))
        self.assertFalse(st.comparison_anchors(question,past,{'A':{},'B':dict(source_scope='temporary_document')},fragments))

class OriginalQuotePage(unittest.TestCase):
    def setUp(self):
        import hashlib
        page=['图形说明。','分组数据。']
        text='\n\n'.join(page)
        self.c=dict(book_id='a',original_chunk_id='z',source_sha256='f'*64,version='v',
                    text=text,semantic_text=text,pdf_page_start=3,pdf_page_end=4,
                    source_blocks=[dict(text_span=[0,len(t)],text_sha256=hashlib.sha256(t.encode()).hexdigest(),
                                        pdf_page=3+i) for i,t in enumerate(page)])
        self.e=dict(book_id='a',chunk_id='e',original_chunk_id='z',id='E2',source_sha256='f'*64,version='v',
                    pdf_pages=[3,4],text=text)
        self.b=[dict(support=[dict(evidence_id='E2',quote=page[1])])]
    def pages(self):
        return sr.quote_pages(self.e,self.b,SimpleNamespace(chunks={'e':self.c}))
    def test_precise_jump_for_second_page(self):
        self.assertEqual(self.pages(),[4])
        self.b[0]['support'][0]['quote']=self.c['text']
        self.assertEqual(self.pages(),[3,4])
    def test_no_jump_when_text_is_ambiguous_or_mismatched(self):
        for change in [dict(text='changed'),dict(version='w'),dict(source_sha256='d'*64),
                       dict(source_scope='temporary_document'),dict(book_id='other')]:
            before=self.e.copy()
            self.e.update(change)
            self.assertEqual(self.pages(),[])
            self.e=before
        self.b[0]['support'][0]['quote']='。'
        self.assertEqual(self.pages(),[])
        self.b[0]['support'][0]['quote']='分组'
        self.c['source_blocks'][0]['text_sha256']='0'*64
        self.assertEqual(self.pages(),[])
    def test_no_extra_page_for_unrelated_citations(self):
        self.b[0]['support'][0]['evidence_id']='E3'
        self.assertEqual(self.pages(),[])
    def test_more_evidence_after_reading_a_page(self):
        check=fixtures.CompareRepresentationsTests().check
        self.assertTrue(check('现在只有几个测点，我还需要哪些证据才能继续判断？'))
        self.assertFalse(check('图中有几个测点？'))
        self.assertFalse(check('还需要哪些证据？请读出原图的坐标。'))

class PairedDiagrams(unittest.TestCase):
    def setUp(self):
        self.c=dict(content_type='text',book_ref='a',semantic_text='入射光（图2.2a），折射光（图2.2b）。',pdf_page_start=7,pdf_page_end=7)
        self.chunks={'other':dict(self.c,semantic_text='另两幅图，图2.3、图2.4'),
            'target':self.c,'image':dict(self.c,content_type='image')}
        self.r={'selected_ids':['other'],'planned_order':['other','target']}
    def run_lookup(self):
        from localmm_rag.vision import paired_panel
        return paired_panel('例图中这两种情况，两侧的箭头分别怎么读？',['我把入射光搞混了'],self.r,self.chunks,{'a':{}})
    def test_choose_one_shared_figure_over_separate_nearby_mentions(self):
        self.assertEqual(self.run_lookup(),'target')
    def test_require_unambiguous_relevant_approved_source(self):
        for change in [dict(source_scope='temporary_document'),dict(book_ref='b'),dict(pdf_page_end=8),
                       dict(semantic_text='直线图2.2a，折线图2.2b'),dict(semantic_text='入射光，图2.2a，图2.3b')]:
            self.chunks['target']=dict(self.c,**change)
            self.assertFalse(self.run_lookup())
    def test_request_for_more_evidence_not_counting(self):
        check=fixtures.CompareRepresentationsTests().check
        self.assertTrue(check('我这次只有几个观测点，想接着做还得有哪些证据？'))
        self.assertFalse(check('需要哪些证据？原图有几个点，填在哪里？'))

    def test_prefer_explicit_same_sentence_comparison(self):
        self.chunks['other']['semantic_text']='先看入射光图3.1a。再看图3.1b。'
        self.assertEqual(self.run_lookup(),'target')
        self.chunks['other']['semantic_text']='入射光图3.1a和图3.1b。'
        self.assertFalse(self.run_lookup())


class LinkLabels(unittest.TestCase):
    def test_reference_ranges_are_not_image_views(self):
        from localmm_rag.engine import RagEngine
        engine=RagEngine.__new__(RagEngine)
        e=dict(id='E4',pdf_pages=[5,7],quote_pdf_pages=[5,6,7,8],attached_pdf_pages=[6])
        line=engine._source_line(e,'http://127.0.0.1')
        self.assertIn('[PDF页5–7]',line)
        self.assertIn('[附图页6]',line)
        self.assertIn('[引文页7]',line)
        self.assertEqual(line.count('#page=6'),1)
        self.assertNotIn('#page=8',line)

class ControlledComparison(unittest.TestCase):
    def setUp(self):
        self.question='如果电阻不变，电流变小了，结果会往哪边变？'
        self.prior=['如何求出输出功率？']
        self.rows=[dict(book_ref='a',source_sha256='a'*64,version='v',content_type='text',text='输出功率的求法',chunk_id='one')]
        self.c=dict(book_ref='a',book_id='b',source_sha256='a'*64,version='v',original_chunk_id='c',
                    content_type='text',chunk_id='two',book_title='基础课',pdf_page_start=3,pdf_page_end=4,
                    image_paths=[],semantic_text='在相同的电阻下，如果电流较小，则输出功率较低。如果电流较大，则输出功率较高。')
    def search(self,c,order=('two',)):
        return sr.controlled_comparison(self.question,self.prior,self.rows,[],dict(planned_order=order),
                                        SimpleNamespace(chunks={'two':c}))
    def test_ranked_same_book_directional_pair(self):
        self.assertEqual(list(self.search(self.c)),['two'])
    def test_skip_unranked_or_other_scope_or_incomplete(self):
        self.assertFalse(self.search(self.c,()))
        for change in [dict(source_scope='temporary_document'),dict(version='other'),dict(source_sha256='0'*64),
                       dict(semantic_text='电流越大则输出功率越高。'),dict(book_ref='b')]:
            self.assertFalse(self.search(dict(self.c,**change)))
        self.prior=['如何求出振动频率？']
        self.assertFalse(self.search(self.c))

    def test_shorter_and_longer_target_names(self):
        for term in ['功率','电功率','电路输出功率']:
            self.prior=['我怎么求'+term+'？']
            self.rows[0]['text']=term+'的求法'
            self.assertTrue(self.search(dict(self.c,semantic_text=self.c['semantic_text'].replace('输出功率',term))))

class WorkingVariables(unittest.TestCase):
    def setUp(self):
        self.chunks={'a':dict(chunk_id='a',book_ref='r',version='v',source_sha256='a'*64,
                             content_type='text',source_kind='pdf',pdf_page_start=2,pdf_page_end=2)}
        self.book={'r':dict(version='v',source_sha256='a'*64)}
        self.r=dict(planned_order=['a'],selected_ids=['b'])
    def pick(self,q,old,text):
        from localmm_rag import study_task as st
        self.chunks['a']['semantic_text']=text
        return st.task_equation(q,old,self.r,self.chunks,self.book)
    def test_replaced_variable_selects_its_own_equation(self):
        sample='无功功率的表达式：\n\nQ = U I sin(x)\n\n式中，U 表示有效值。'
        self.assertEqual(self.pick('现在改成求无功功率，还能照算吗？',['有功功率怎么求？'],sample),'a')
        self.assertFalse(self.pick('改成求电容呢？',['有功功率怎么求？'],sample))
        self.chunks['a']['source_scope']='temporary_document'
        self.assertFalse(self.pick('现在改成求无功功率，还能照算吗？',['有功功率怎么求？'],sample))
    def test_unmodified_conditions_recover_definition(self):
        q='如果只有位置变了，强度不变，刚才那个地方会怎样？'
        text='以 R 表示反射函数，R = a/b，表示相对比。'
        self.assertEqual(self.pick(q,['反射函数是什么意思？','定点能量怎么比？'],text),'a')
        self.assertFalse(self.pick(q,['另一个问题，反射函数怎么算？'],text))
        self.assertFalse(self.pick('下一题。', ['反射函数是什么？'],text))
    def test_question_about_limits_is_not_an_image_inspection(self):
        check=fixtures.CompareRepresentationsTests().check
        q='结合书中的公式解释，哪些变化只看截图还判断不了？'
        self.assertTrue(check(q))
        self.assertFalse(check(q,attachments_input=[1]))
        self.assertFalse(check('读出截图右边的公式。'))

class ApplicableEquationText(unittest.TestCase):
    def test_recover_swap_and_its_rule_without_sending_prior_turn(self):
        p=['假设左边的电量比右边大，能按公式算吗？']
        q='左右两边电量互换，刚才的大小关系还对吗？'
        row=dict(chunk_id='x',content_type='text',text='记电量为 Q，Q = It。电量之差与电流有关。')
        self.assertEqual(sr.exercise_formula(q,p,[row],{}),{'x':[[0,len(row['text'])]]})
        self.assertFalse(sr.exercise_formula(q,p,[dict(row,source_scope='temporary_document')],{}))
        self.assertFalse(sr.exercise_formula(q,['今天学什么？'],[row],{}))
    def test_active_equation_does_not_translate_to_whole_page(self):
        text='电势的表达式：\n\nU = W/q\n\n式中，W 表示做功。'
        r=dict(chunk_id='a',content_type='text',text=text+'\n\n无关的课程安排。')
        result=sr.exercise_formula('换成电势呢？',['电流怎么计算？'],[r],dict(active_equation='a'))
        self.assertTrue(result)
        self.assertNotIn('课程安排',''.join(r['text'][a:b] for a,b in result['a']))

class PriorMotion(unittest.TestCase):
    def test_only_literal_public_quantity_changes_from_typed_problem(self):
        from localmm_rag.lesson_givens import extract
        history=['如果整块图案只向右移动，形状和强度都没变，刚才的读数呢？']
        q='把刚才的例子对到公式上，哪些变化从截图还判断不了？'
        src=[dict(text='若形状和强度都没有改变，仪器上的读数随时间变化。')]
        self.assertEqual(extract(q,history,src),['只向右移动','形状和强度都没变'])
        for query in ['刚才的例子，我上传的截图里是什么？','用刚才的例子和我的私人截图解读公式。','刚才的例子，截图数值是多少？']:
            self.assertFalse(extract(query,history,src))
        for extra in ['我上传了截图。','今天我的手机号码不变。','换个问题。','这是假设不成立的情况。另一个问题。']:
            self.assertFalse(extract(q,[extra]+history,src))
    def test_no_recycling_draft_or_personal_record_as_given(self):
        from localmm_rag.lesson_givens import extract
        q='我笔记里写了一个判断，能用刚才的球帮我查一下吗？'
        src=[dict(text='球的速度可以改变，所有球都在轨道上。')]
        history=['球明明都往右滚，如何求速度？']
        self.assertFalse(extract(q,['球明明都往右滚，快慢不一致会怎样？'],src))
        self.assertEqual(extract(q,history,src),['都往右滚'])
        for prefix in ['我笔记上写的，','上传的资料上，','假设，','同学说，']:
            self.assertFalse(extract(q,[prefix+history[0]],src))
        for extra in ['方向反过来。','球已停下。','改成向上运动。','换道题。','这是我的地址。']:
            self.assertFalse(extract(q,history+[extra],src))
        self.assertFalse(extract(q,history,[dict(text='与题意无关的文字。')]))

class CrossedComparisons(unittest.TestCase):
    def setUp(self):
        self.start='我看装配图和零件图都用线段表示长度，两张图是一样的吗？'
        self.update='刚才说错了，我比的是两张不同时间的零件图。原来的解释还能用吗？'
        self.end='能把前后两种办法一起比较吗？'
        self.past=[self.start,'回到刚才，两次都在同一位置。']
        self.src=[dict(text='装配图和零件图有各自的用途。'),dict(text='零件图上注有实际长度。')]
    def test_retain_paired_axes_but_no_inferred_claim(self):
        from localmm_rag.lesson_givens import extract
        facts=extract(self.end,self.past+[self.update],self.src)
        self.assertEqual(facts,['装配图和零件图','同一位置','不同时间的零件图'])
        self.assertEqual(extract(self.update,self.past,self.src),facts[:2])
        self.assertEqual(extract(self.update,[self.start,'两次是不是同一位置？'],self.src),facts[:1])
    def test_ignore_ambiguous_private_and_retracted_comparisons(self):
        from localmm_rag.lesson_givens import extract
        for s in ['这是我之前上传的附件。','换个问题。','我的手机号变了。','我说过的条件全部作废。']:
            self.assertFalse(extract(self.end,[self.start,s,self.update],self.src))
        self.assertFalse(extract(self.end,self.past+[self.update],self.src[1:]))
        self.assertFalse(extract('你还记得吗？',self.past+[self.update],self.src))
    def test_subtraction_order_is_a_rule(self):
        check=fixtures.CompareRepresentationsTests().check
        self.assertTrue(check('差分式里谁放前面？我想知道符号的顺序。'))
        self.assertFalse(check('原图里右边的符号怎么写？'))

class LegendOfComparedQuantity(unittest.TestCase):
    def test_scoped_legend_containing_previous_quantity(self):
        row=dict(chunk_id='a',content_type='text',book_ref='src',source_sha256='0'*64,version='v',book_id='test',
                 book_title='工业制图',original_chunk_id='a',image_paths=[],pdf_page_start=2,pdf_page_end=2,
                 semantic_text='h——标高，以数字表示。\n\nL——长度，以细线表示，单位为毫米。')
        e=dict(row,chunk_id='b',text='装配图和零件图上的尺寸标注方法。')
        active=['我看装配图和零件图都是用线段表示长度，画法相同吗？']
        r=dict(planned_order=['a'])
        q='我说错了，比的是两张不同时间的零件图。'
        for c,expect in [(row,True),(dict(row,source_scope='temporary_document'),False),
                         (dict(row,version='old'),False)]:
            reserve=[]
            chosen=sr.compared_symbol(q,active,[e],reserve,r,SimpleNamespace(chunks={'a':c}))
            self.assertEqual(bool(chosen),expect)
            if expect:
                left,right=chosen['a'][0]
                self.assertTrue(c['semantic_text'][left:right].startswith('L——'))
        self.assertFalse(sr.compared_symbol('能再解释一遍？',active,[e],[],r,SimpleNamespace(chunks={'a':row})))

    def test_repeated_context_does_not_keep_the_old_axis_or_whole_turn(self):
        from localmm_rag.lesson_givens import extract
        src=[dict(text='装配图和零件图都有长度。')]
        q='刚才说错了，比的是不同时间的零件图。原来的条件还能用吗？'
        spec='我看装配图和零件图的尺寸，想比较一下。'
        self.assertFalse(extract(q,['装配图和零件图'],src))
        self.assertEqual(extract(q,[spec,'在同一时刻看。'],src),['装配图和零件图'])
        self.assertFalse(extract(q,[spec,'我问的是另一个人的表。'],src))
        self.assertFalse(extract(q,[spec,'重来一次。'],src))
        self.assertFalse(extract(q,[spec,'我想看个人档案。'],src))

class Contributions(unittest.TestCase):
    def test_total_and_components_stay_together(self):
        def check(q,text,past=None):
            return sr.component_total(q,past or ['我在看电压变化，怎么理解？'],
                [dict(chunk_id='r',source_kind='pdf',content_type='text',text=text)])
        source='式中 $a$ 是电压变化的一部分，又称为分量甲。\n\n另外， $b$ 为分量乙。\n\n由各项的意义，电压变化等于分量甲加上分量乙。\n\n参考建议。'
        for q in ['能从算式讲一下吗？','可是测出来的反而低了，我判断错了吗？']:
            ans=check(q,source)
            self.assertTrue(ans)
            a,b=ans['r'][0]
            self.assertEqual(source[a:b],source.split('\n\n参考')[0])
        self.assertFalse(check('是公式的问题吗？',source,['今天吃饭了吗？']))
        self.assertFalse(check('上传截图判断错了？',source))
        self.assertFalse(check('公式里是什么？',source.replace('加上','去掉')))
    def test_changed_direction_and_factor_are_literal_and_relevant(self):
        from localmm_rag.lesson_givens import extract
        prev='车速加倍，方向改成沿着轨道线走，耗时更少吗？'
        q='可是这次结果反而慢了，我的判断错了吗？'
        docs=[dict(text='车速由各分量合成。在轨道线上运动，车速不能只看一个分量。')]
        self.assertEqual(extract(q,[prev],docs),['车速加倍','方向改成沿着轨道线走'])
        for bad in ['老师说'+prev,prev.replace('轨道线','我家'),prev.replace('加倍','没加倍'),prev.replace('方向','姓名')]:
            self.assertFalse(extract(q,[bad],docs))
        self.assertFalse(extract(q,[prev],[]))
        self.assertFalse(extract('能继续吗？',[prev],docs))

class DirectionDefinitions(unittest.TestCase):
    def test_user_need_not_know_the_technical_label(self):
        from localmm_rag import study_task as st
        r=dict(book_ref='a',version='v1',source_sha256='b'*64,content_type='text',
               pdf_page_start=7,pdf_page_end=7,book_id='s',book_title='手册',image_paths=[],original_chunk_id='x')
        c={'x':dict(r,chunk_id='x',semantic_text='关于线路安排的另一个例子。'),
           'y':dict(r,chunk_id='y',semantic_text='K——航班方向，按出发点指向目的地。')}
        for change,expected in [({},'y'),(dict(version='v2'),'x'),(dict(source_scope='temporary_document'),'x')]:
            ret={'selected_ids':['x']}
            st.prioritize_direct_sources(ret,dict(c,y=dict(c['y'],**change)),'北航班是往北去吗？',[])
            self.assertEqual(ret['selected_ids'][0],expected)
        ret={'selected_ids':['x']}
        st.prioritize_direct_sources(ret,c,'机场怎么走？',[])
        self.assertEqual(ret['selected_ids'],['x'])

class ReuseTypedMeasurements(unittest.TestCase):
    before='已知100米的水流是东流3米每秒，200米是东流12米每秒。怎么计算？'
    query='改一下，下面仍然是12米每秒，方向变成北流，刚才的算法对吗？'
    def result(self, previous=None, question=None, source='水流的方向与大小'):
        from localmm_rag import lesson_givens as g
        return g.extract(question or self.query,[previous or self.before],[{'text':source}])

    def test_literal_reused_if_direction_word_missing_from_explanation(self):
        self.assertEqual(self.result(),['100米的水流是东流3米每秒'])
        self.assertEqual(self.result(question=self.query.replace('12米','3米')),['200米是东流12米每秒'])

    def test_exclude_ambiguous_private_or_untyped(self):
        for before in ('我猜'+self.before, self.before.replace('水流','小明'), '学号'+self.before,
                       self.before.replace('东流','小流'),self.before.replace('3米','12米'),
                       self.before.replace('已知',''),self.before.replace('200米','100米')):
            with self.subTest(previous=before):self.assertEqual(self.result(before),[])
        for q in ('上面的条件不要了。'+self.query, self.query.replace('12米','112米'),
                  self.query.replace('北流','北侧'), self.query+'另外把其他数据都改掉'):
            with self.subTest(query=q):self.assertEqual(self.result(question=q),[])
        self.assertEqual(self.result(source='缺少相关解释'),[])

    def test_measurement_not_lost_when_asking_for_a_demonstration(self):
        self.assertEqual(self.result(self.before.replace('怎么计算？','带我算算行吗？')),['100米的水流是东流3米每秒'])
        self.assertEqual(self.result(self.before.replace('3米每秒','3.0米每秒').replace('12米每秒','3米每秒'),
                                     self.query.replace('12米','3米')),[])
        self.assertEqual(self.result(question=self.query.replace('12米','112米'), source='水流与东流的关系'),[])

class PairedLegendNavigation(unittest.TestCase):
    def test_original_and_legend_have_same_scope(self):
        from localmm_rag.study_task import prioritize_legend_pair
        common=dict(book_ref='manual',book_id='id',source_sha256='c'*64,version='a',book_title='实验手册',
                    pdf_page_start=6,pdf_page_end=6,heading_block_ids=['one','two'],original_chunk_id='x')
        base=dict(common,chunk_id='a',content_type='text',semantic_text='UU——电压，用刻度表示。一格表示2 V，三格表示6 V。')
        fig=dict(common,chunk_id='b',content_type='image',semantic_text='',image_paths=['scale.png'])
        ctx={'messages':[dict(role='user',content='电压标尺怎么看？')],'omitted_messages':0}
        def rank(**changes):
            ret=dict(selected_ids=['a'])
            prioritize_legend_pair('在哪能看到教材的原图？',ctx,ret,dict(a=base,b=dict(fig,**changes)))
            return ret['selected_ids']
        self.assertEqual(rank(),['a','b'])
        for changed in [dict(heading_block_ids=['one','other']),dict(version='b'),dict(source_scope='temporary_document'),
                        dict(book_ref='other'),dict(source_sha256='e'*64),dict(pdf_page_start=12,pdf_page_end=12)]:
            self.assertEqual(rank(**changed),['a'])

class CorrectionCard(unittest.TestCase):
    def card(self, answer, *, given='导线正好垂直于磁场', later='为什么图上要标出方向？'):
        from localmm_rag.learning_notes import personal_revision
        prompts=['我只看导线长不长，就认为有正电流。','刚才忘了说，'+given+'，原判断怎么改？',later]
        messages=[m for q,r in zip(prompts,['先核实。',answer,'核对教材。']) for m in (
                  dict(role='user',content=q),dict(role='assistant',content=r))]
        step=dict(kind='judgement',term='正电流')
        idx=SimpleNamespace(chunks={'k':dict(semantic_text='导线和磁场。感应电流有正电流、负电流等约定。')})
        personal_revision(step,messages,idx)
        return step.get('revision')

    def test_only_the_same_variable_from_a_cited_correction(self):
        result=self.card('电压为零，由题设可推出该处感应电流为零。 [E4]')
        self.assertEqual(result,dict(given='导线正好垂直于磁场',quantity='感应电流',effect='为零'))
        for msg in ('电压为零。 [E4]','可推出感应电流为零。','可推出感应电流为零，因此感应电流增大。 [E4]',
                    '并非感应电流为零。 [E4]','可能感应电流为零。 [E4]','所以感应电流不为零。 [E4]'):
            self.assertIsNone(self.card(msg),msg)
        self.assertIsNone(self.card('故感应电流为零。 [E5]',later='刚才说错了，换个情况。'))
        self.assertIsNone(self.card('故感应电流为零。 [E5]',given='姓名等于某某'))

class RelatedExplanations(unittest.TestCase):
    def run_extract(self, given, q='为什么图上看速度，公式看电压？两个说法能一起讲吗？'):
        from localmm_rag.lesson_givens import extract
        return extract(q,[given],[dict(text='电压、速度以及直线轨道的方向')])

    def test_changed_path_underlies_graph_and_equation(self):
        given='刚才忘了说，导体恰好顺着直线轨道滑行，原来的判断怎么改？'
        self.assertEqual(self.run_extract(given),['顺着直线轨道滑行'])
        for other in (given.replace('直线轨道','某个小区'),given.replace('导体','同学'),given.replace('恰好','不再'),
                      '我的地址。'+given,given+'我说错了'):
            self.assertFalse(self.run_extract(other),other)
        for q in ('换个问题，图和公式两个说法呢？','为什么这两个说法冲突？','不看之前的条件，图和公式两个说法怎么联系？'):
            self.assertFalse(self.run_extract(given,q),q)

class AlignViews(unittest.TestCase):
    def test_only_a_literal_joint_reference_from_the_selected_edition(self):
        from localmm_rag import study_task as st
        q='电压曲线和功率图在一起比较，要先对齐哪些东西？'
        a=dict(content_type='text',source_sha256='f'*64,book_id='a',book_title='实验',book_ref='manual',
               pdf_page_start=1,pdf_page_end=1,version='v',original_chunk_id='a',chunk_id='a',semantic_text='电压曲线的极值分别在两端。')
        b=dict(a,chunk_id='b',semantic_text='电压曲线。坐标中各测点应使用同一时刻同一仪器的读数。')
        for diff in ({},{'source_scope':'temporary_document'},{'version':'z'},{'book_ref':'x'},{'source_sha256':'g'*64},
                     {'semantic_text':'功率。根据同一时刻同一仪器的读数绘制。'},{'semantic_text':'电压曲线采用相同量程。'}):
            ret=dict(selected_ids=['a'])
            st.prioritize_direct_sources(ret,dict(a=a,b=dict(b,**diff)),q,[])
            self.assertEqual(ret['selected_ids'],['a'] if diff else ['b','a'])

    def test_reopen_a_field_and_its_change_preserving_picture(self):
        from localmm_rag import study_task as st
        q='图里的数据间隔半小时，能拿来比吗？'
        a=dict(content_type='image',source_sha256='b'*64,book_id='manual',book_title='操作',
               book_ref='manual',pdf_page_start=1,pdf_page_end=1,version='v',original_chunk_id='a',
               chunk_id='a',semantic_text='样例')
        b=dict(a,content_type='text',chunk_id='b',semantic_text='VV——电压，读数以伏特为单位。\nVD——电压变化，两个读数的差值。')
        prev=['图里的电压在哪儿看？','电压旁边的正负号是什么意思？','昨天的数字能相减吗？']
        def lookup(history,**other):
            ret=dict(selected_ids=['a'],visual_target={'chunk_id':'a'})
            st.prioritize_direct_sources(ret,dict(a=a,b=dict(b,**other)),q,history)
            return ret['selected_ids']
        self.assertEqual(lookup(prev),['a','b'])
        self.assertEqual(lookup(prev[1:]),['a'])
        self.assertEqual(lookup(prev,source_scope='temporary_document'),['a'])
        self.assertEqual(lookup(prev,version='old'),['a'])
