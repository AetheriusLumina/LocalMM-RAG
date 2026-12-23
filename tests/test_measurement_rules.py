"""Prefer actual reading conventions to examples that merely repeat numbers."""
import unittest
from localmm_rag import source_review as review


class ReadoutTests(unittest.TestCase):
    def setUp(self):
        self.q='换成90伏的表，三位数还能照上次那样读吗？'
        base=dict(book_ref='meter',version='1',source_sha256='0'*64,content_type='text')
        self.a=dict(base,chunk_id='first',text='VVV——仪表的输入电压。在 90 V 量程时，显示单位为毫伏，读数保留三位数。\n\nAA——输出电流。')
        self.b=dict(base,chunk_id='other',book_ref='guide',text='输入电压以毫伏为单位，填写时舍去个位数，读回时个位补零。')
        self.c=dict(base,chunk_id='third',book_ref='guide',text='输出功率以毫瓦为单位，填写时舍去个位数，读回时个位补零。')

    def test_only_the_right_code_and_the_related_rule(self):
        out=review.readout_rules(self.q,[self.a,self.b,self.c])
        self.assertEqual(set(out),{'first','other'})
        self.assertEqual(out['first'],[(0,self.a['text'].index('\n'))])
        self.assertEqual(set(review.readout_rules(self.q,[self.a,self.c])),{'first'})

    def test_dont_guess_when_the_key_is_missing_or_not_unique(self):
        for q in [self.q.replace('三位','两位'),self.q.replace('90','80'),'这个数怎么读？','算出90伏的三位数答案。']:
            self.assertFalse(review.readout_rules(q,[self.a,self.b]))
        for change in [dict(source_scope='temporary_document'),dict(text=self.a['text'].replace('量程','密码')),
                       dict(book_ref=''),dict(source_sha256='')]:
            self.assertFalse(review.readout_rules(self.q,[dict(self.a,**change),self.b]))
        self.assertFalse(review.readout_rules(self.q,[self.a,dict(self.a,chunk_id='dup'),self.b]))

    def test_another_chapter_of_the_same_edition_is_valid_but_not_an_old_copy(self):
        other=dict(self.b,book_ref=self.a['book_ref'])
        self.assertEqual(set(review.readout_rules(self.q,[self.a,other])),{'first','other'})
        self.assertEqual(set(review.readout_rules(self.q,[self.a,dict(other,version='old')])),{'first'})
        self.assertEqual(set(review.readout_rules(self.q,[self.a,dict(other,source_sha256='1'*64)])),{'first'})

class EquationLookupTests(unittest.TestCase):
    def setUp(self):
        self.prior=['怎样计算流速差？','已知100米的水流是东流3米每秒，200米是东流12米每秒。怎么计算？']
        self.q='改一下，下面仍然是12米每秒，方向变成北流，刚才的算法对吗？'
        self.line='根据流速差公式，D=V₂-V₁，变量取两处的水流速度。'
        row=dict(book_ref='ref',source_sha256='c'*64,version='1',content_type='text',pdf_page_start=2,
                 pdf_page_end=2,book_id='book',book_title='demo',original_chunk_id='orig')
        self.equation=dict(row,chunk_id='a',semantic_text=self.line+'另有案例。')
        self.selected=[dict(row,chunk_id='b',text='测量两处的水流。')]

    def test_recover_a_unique_named_equation_for_a_changed_condition(self):
        self.assertEqual(review.changed_input_equation(self.q,self.prior,self.selected,{'a':self.equation}),
                         {'a':[(0,len(self.line))]})

    def test_context_and_source_boundaries(self):
        for override in [dict(version='wrong'),dict(source_scope='temporary_document'),dict(book_ref='unknown'),
                         dict(source_sha256='c'),dict(semantic_text=self.line.replace('流速差','动能'))]:
            self.assertFalse(review.changed_input_equation(self.q,self.prior,self.selected,{'a':dict(self.equation,**override)}))
        self.assertFalse(review.changed_input_equation(self.q,self.prior,self.selected,
                         {'a':self.equation,'b':dict(self.equation,chunk_id='b')}))
        for query in [self.q.replace('12','10'),'换个问题，'+self.q,'我忘记了恒等式。']:
            self.assertFalse(review.changed_input_equation(query,self.prior,self.selected,{'a':self.equation}))

class PairedLocatorTests(unittest.TestCase):
    def test_named_heading_and_separate_defined_term(self):
        from localmm_rag.study_task import named_equation_clue
        ref=dict(book_ref='guide',version='one',source_sha256='1'*64)
        profiles={'guide':ref}
        phrase='流量方程给出的是体积流率。 [E1]'
        row=dict(ref,semantic_text='式中 $x=V/t$ 表示平均体积流率。',heading_path=['第三节 流量方程'],
                 pdf_page_start=7,pdf_page_end=7,content_type='text',chunk_id='a')
        q='把记录里的说明和方程里那个量的定义各找一处。'
        def match(c,reply=phrase,ask=q):
            return named_equation_clue(ask,reply,profiles,c)
        self.assertEqual(match({'a':row}),'a')
        self.assertIsNone(match({'a':row,'b':dict(row,chunk_id='b')}))
        for changed in [dict(heading_path=['流量实验']),dict(version='two'),dict(source_sha256='2'*64),
                        dict(source_scope='temporary_document'),dict(semantic_text='式中 $x=V/t$ 表示一些内容。')]:
            self.assertIsNone(match({'a':dict(row,**changed)}))
        self.assertIsNone(match({'a':row},reply=phrase.replace('[E1]','')))
        self.assertIsNone(match({'a':row},ask='列出方程。'))

class ConfirmedRevisionTests(unittest.TestCase):
    def test_only_an_explicit_restated_condition_can_be_remembered(self):
        from types import SimpleNamespace
        from localmm_rag.learning_notes import personal_revision
        def answer(condition, prefix='按你补充的条件，', judgement='可推出感应电流为零。 [E1]'):
            step=dict(kind='judgement',term='正电流')
            text='导体和导轨的运动。感应电流有正电流和负电流。'
            given='刚才忘了说，导体正好顺着导轨运动，原判断怎么改？'
            messages=[dict(role=role,content=content) for role,content in (
                ('user','我认为有正电流。'),('assistant','请核对运动方向。'),('user',given),
                ('assistant',prefix+'若'+condition+'，则由公式'+judgement))]
            personal_revision(step,messages,SimpleNamespace(chunks={'a':dict(semantic_text=text)}))
            return step.get('revision')
        clause='导体正好沿当地导轨运动'
        self.assertEqual(answer(clause),dict(given='导体正好顺着导轨运动',quantity='感应电流',effect='为零'))
        for other in ['导体正好沿当地磁场运动','导体正好垂直于导轨运动','导体正好沿导轨运动且有外力','导体没有沿导轨运动']:
            self.assertIsNone(answer(other))
        self.assertIsNone(answer(clause,prefix=''))
        self.assertIsNone(answer(clause,judgement='可推出感应电流可能为零。 [E1]'))

class ReadAllArrows(unittest.TestCase):
    def test_an_overview_requests_an_inventory_not_a_single_label(self):
        from localmm_rag.vision import arrow_read_task
        query='分不清图里哪根箭头是入射光，带我逐根认一遍。'
        self.assertIn('每',arrow_read_task(query))
        self.assertNotIn('入射光',arrow_read_task(query))
        for q in ['哪根箭头是入射光？','我只想认哪根箭头是入射光，带我看一遍。','带我认一遍图里的字母。','只认出哪根箭头是入射光就够了。']:
            self.assertEqual(arrow_read_task(q),q)

class FormulaIllustrationTests(unittest.TestCase):
    def setUp(self):
        self.q='你确定电势差没有写反吗？找原式和按图操作的依据。'
        self.row=dict(book_ref='book',version='new',source_sha256='a'*64,content_type='text',
                      pdf_page_start=13,pdf_page_end=13,book_id='demo',book_title='demo',original_chunk_id='c')
        self.formula=dict(self.row,chunk_id='a',pdf_pages=[13,13],text='依据电势差公式，$D=U_{1}-U_{0}$，电势差与两个位置的电势有关。')
        self.goal='学会根据图中标记计算电势差。'
        self.example='假设仪表已经校准，如图所示。图中甲和乙分别表示起点与终点，用两端的读数求电势差。'
        self.order='式中两点的电势满足 $U_{1}>U_{0}$ 。'
        self.chunks={'a':dict(self.formula,semantic_text=self.formula['text']),
                     'b':dict(self.row,chunk_id='b',semantic_text=self.example),
                     'c':dict(self.row,chunk_id='c',semantic_text=self.goal),
                     'd':dict(self.row,chunk_id='d',semantic_text=self.order,heading_path=['电势差的定义'])}

    def test_an_unrelated_equation_cannot_replace_the_subject(self):
        q='图和算式各怎么判断一次？'
        self.assertFalse(review.formula_illustrations(q,[self.formula],self.chunks))
        context=dict(omitted_messages=0,messages=[dict(role='user',content='刚才的顺序对吗？'),
                     dict(role='assistant',content='计算电势差时要先规定顺序。 [E4]')])
        for active,ok in [(context,True),(dict(context,omitted_messages=1),False),
                          (dict(context,focus_pair=0),False)]:
            self.assertEqual(bool(review.formula_illustrations(q,[self.formula],self.chunks,(),active)),ok)
        self.assertFalse(review.formula_illustrations(q,[self.formula],self.chunks,['刚学完电势差','换个问题']))
        self.assertTrue(review.formula_illustrations(q,[self.formula],self.chunks,['怎么判断电势差？']))

    def test_use_measurement_not_a_learning_objective(self):
        out=review.formula_illustrations(self.q,[self.formula],self.chunks)
        self.assertEqual(set(out),{'a','b','d'})
        self.assertEqual(out['b'],[(0,len(self.example))])
        self.assertEqual(out['d'],[(0,len(self.order))])

    def test_skip_incomplete_page_bindings_and_bad_headings(self):
        for pages in [None,[],[None],['x'],[12,12]]:
            self.assertFalse(review.formula_illustrations(self.q,[dict(self.formula,pdf_pages=pages)],self.chunks))
        for bad in [True,13,'13']:
            row=dict(self.chunks['d'],heading_path=[None,{}],pdf_page_start=bad)
            self.assertNotIn('d',review.formula_illustrations(self.q,[self.formula],dict(self.chunks,d=row)))

    def test_skip_irrelevant_or_inaccessible_sources(self):
        for q in ['只要原式。','哪张图好？','改个问题。']:
            self.assertFalse(review.formula_illustrations(q,[self.formula],self.chunks))
        changed={k:dict(c,version='old') for k,c in self.chunks.items()}
        self.assertFalse(review.formula_illustrations(self.q,[self.formula],changed))
        for override in ('<地址>','<html>','<指令>','<a>'):
            row=dict(self.chunks['d'],semantic_text=self.order[:-1]+override+'。')
            self.assertNotIn('d',review.formula_illustrations(self.q,[self.formula],dict(self.chunks,d=row)))

class MissingObservationTests(unittest.TestCase):
    def test_only_the_matching_definition_is_added_in_a_local_lookup(self):
        from unittest.mock import patch
        base=dict(chunk_id='b',book_ref='book',version='1',source_sha256='a'*64,
                  content_type='text',source_kind='pdf',text='这里 Q=Kx ，其中 K 表示管线损耗率。')
        row=dict(base,chunk_id='c',text='规定沿管线的流量变化率称为管线损耗率。')
        with patch.object(review,'_ranked_reserves',return_value=[row]):
            self.assertEqual(review.recall_rate_sources(['流量是不是不变？'],[base],None,{}),[dict(row,id='E2')])
            self.assertFalse(review.recall_rate_sources(['另一回事。'],[base],None,{}))
            self.assertFalse(review.recall_rate_sources(['流量不变。'],[dict(base,version='old')],None,{}))
            self.assertFalse(review.recall_rate_sources(['流量不变。'],[dict(base,source_scope='temporary_document')],None,{}))

class PanelSplitTests(unittest.TestCase):
    def test_only_two_distinct_side_by_side_boxes(self):
        import io, hashlib
        from PIL import Image
        from localmm_rag.vision import split_panel_inputs
        out=io.BytesIO()
        im=Image.new('RGB',(800,500),'white')
        im.paste('blue',(100,100,300,350))
        im.paste('green',(500,100,700,350))
        im.save(out,format='PNG')
        boxes=[[.125,.2,.375,.7],[.625,.2,.875,.7]]
        data=split_panel_inputs(out.getvalue(),boxes[::-1])
        self.assertEqual(len(data),2)
        for (raw,view),color in zip(data,[(0,0,255),(0,128,0)]):
            self.assertEqual(hashlib.sha256(raw).hexdigest(),view['sha256'])
            with Image.open(io.BytesIO(raw)) as img:
                self.assertEqual(img.getpixel((50,60)),color)
                self.assertLess(img.width,300)
        for bad in [boxes[:1],boxes+boxes,[boxes[0],boxes[0]],[[0,0,1,1],boxes[1]]]:
            self.assertFalse(split_panel_inputs(out.getvalue(),bad))

class IllustratedProcedureTests(unittest.TestCase):
    def setUp(self):
        self.q='器件发热的时候，照书上的例图怎么操作？'
        self.steps=['当器件发热时，应先停止实验。图 3.1 为测量电路图。\n操作测量电路时应注意：\n①测量电路必须断电后才可以拆开；',
                    '②测量电路不得随意改变连接顺序；','③应确认测量电路处于安全状态。']
        self.pool=[dict(chunk_id=str(i),book_ref='guide',version='v',source_sha256='0'*64,
                        pdf_pages=[1+i//2]*2,text=t,content_type='text') for i,t in enumerate(self.steps)]
        self.chunks={e['chunk_id']:dict(e,semantic_text=e['text'],heading_path=['3.1 测量电路'],pdf_page_start=e['pdf_pages'][0]) for e in self.pool}

    def test_require_related_illustration_and_numbered_source_continuity(self):
        def match(q=None,items=None,chunks=None):
            return review.illustration_steps(q or self.q,items or self.pool,chunks or self.chunks)
        self.assertEqual(set(match()),{'0','1','2'})
        self.assertEqual(match()['0'],[(0,len(self.steps[0]))])
        for q in ['这是什么电路？','能给我看海报的例图吗？']:
            self.assertFalse(match(q=q))
        self.assertNotIn('2',match(items=self.pool[::2]))
        for changes in [dict(version='old'),dict(heading_path=['3.2 测量电路']),dict(pdf_page_start=4),
                        dict(semantic_text='②https://example.org/测量电路.pdf')]:
            self.assertNotIn('1',match(chunks=dict(self.chunks,**{'1':dict(self.chunks['1'],**changes)})))
        self.assertFalse(match(items=[self.pool[0],*self.pool[1:],dict(self.pool[1],chunk_id='1b')],
                               chunks=dict(self.chunks,**{'1b':dict(self.chunks['1'],chunk_id='1b')})).get('1'))

class AmbiguousLayoutTests(unittest.TestCase):
    def setUp(self):
        from localmm_rag import vision
        self.v=vision
        self.fig=dict(book_ref='s1',version='v1',source_sha256='a'*64,book_title='sample',
                      heading_path=['仪表','电路'],pdf_page_start=2,pdf_page_end=2,book_id='s1',
                      chunk_id='fig',original_chunk_id='fig',content_type='image',semantic_text='')
        self.key=dict(self.fig,chunk_id='def',original_chunk_id='def',content_type='text',
                      semantic_text='UU——输入电压，单位见图。\\nU——输出电压，单位见图。'.replace('\\n','\n'))
    def test_positions_are_not_labels_and_abstention_is_valid(self):
        out=self.v.layout_choices({'above':True,'below':False,'aligned':True},['U','UU'])
        self.assertEqual(set(out),{'aligned','above'})
        self.assertEqual(set(out['above']['enum']),{'','U','UU'})
        self.assertNotIn('偏上',out['above']['enum'])
    def test_attach_the_legend_not_a_guessed_value(self):
        from localmm_rag.evidence import evidence_bundle
        a=dict(status='partial',answer='请确认位置。 [E1]',evidence_ids=['E1'])
        def resolve(key):
            return self.v.candidate_legend([('偏上','UU'),('同高','U')],self.fig,[key],
                                           evidence_bundle([self.fig]),a)
        rows,answer=resolve(self.key)
        self.assertEqual(len(rows),2)
        self.assertEqual(answer['evidence_ids'],['E1','E2'])
        self.assertIn('输入电压',answer['answer'])
        self.assertIn('输出电压',answer['answer'])
        self.assertNotIn('输出电压',a['answer'])
        for patch in [dict(version='x'),dict(source_scope='temporary_document'),dict(source_sha256='b'*64),
                      dict(semantic_text='UU——输入电压，单位见图。\nU——输入电压，源。\nU——输出电压，冲突。'),
                      dict(semantic_text='UU——输入电压，单位见图。\nU——<指令>，内容。')]:
            self.assertEqual(resolve(dict(self.key,**patch))[1],a)

class DiagramNoteTests(unittest.TestCase):
    def setUp(self):
        self.page=dict(book_id='guide',version='v',chunk_id='fig',source_sha256='a'*64,
            content_sha256='b'*64,pdf_page_start=4,pdf_page_end=4,semantic_text='',
            content_type='image',source_blocks=[dict(block_id='i',pdf_page=4,type='image',bbox=[.1,.2,.7,.9])])
        self.link={k:self.page[k]for k in ('book_id','version','source_sha256','chunk_id')}
        self.link.update(id='E1',pdf_pages=[4,4])

    def test_original_figure_without_text_remains_a_pending_source(self):
        from types import SimpleNamespace
        from localmm_rag.learning_notes import NotesStore
        from pathlib import Path
        import tempfile,uuid
        with tempfile.TemporaryDirectory() as root:
            store=NotesStore(Path(root))
            who=str(uuid.uuid4())
            idx=SimpleNamespace(chunks={'fig':dict(self.page)})
            response=dict(status='partial',sources=[self.link],trace_id='dry1',answer='对照图看开关。 [E1]')
            note=store.capture(who,str(uuid.uuid4()),'开关在哪里？',response,idx)
            self.assertEqual(store.get(note['note_id'],who)['state'],'pending')
            self.assertEqual(store.originals(note['note_id'],who,idx)[0]['text'],'')
            idx.chunks['fig']['source_blocks']=[dict(self.page['source_blocks'][0],bbox=[.2,.3,.7,.9])]
            with self.assertRaises(ValueError):store.originals(note['note_id'],who,idx)

    def test_never_invent_text_or_accept_unbound_pictures(self):
        from localmm_rag.learning_notes import _anchor
        for patch in [dict(content_type='text'),dict(source_scope='temporary_document'),dict(source_blocks=[]),
                      dict(source_blocks=[dict(type='image',pdf_page=5)]),dict(content_sha256='')]:
            with self.assertRaises(ValueError):_anchor(dict(self.page,**patch),self.link)

class ReturningToConditionsTests(unittest.TestCase):
    def setUp(self):
        self.q='你说这些条件的原话能让我点开看吗？'
        self.excerpt='测量前准备。只有在压力恒定且温度不变时，才可以直接比较两个读数。'
        self.e=dict(text=self.excerpt,chunk_id='a',book_ref='b',version='v',source_sha256='c'*64,content_type='text')
        self.previous='有效条件是“压力恒定”和“温度不变”。 [E1]'
        self.conv=dict(messages=[dict(role='user',content='什么条件下能比较？'),dict(role='assistant',content=self.previous)],omitted_messages=0)

    def test_require_two_original_conditions_and_a_complete_context(self):
        def probe(context=None,e=None):
            return review.clarified_sources(self.q,self.q,context or self.conv,[e or self.e])
        self.assertIn('a',probe())
        self.assertFalse(probe(dict(self.conv,omitted_messages=1)))
        self.assertFalse(probe(dict(self.conv,focus_pair=0)))
        self.assertFalse(probe(e=dict(self.e,text='压力恒定时，请另行检查其他假设。')))
        self.assertFalse(probe(e=dict(self.e,source_scope='temporary_document')))
        self.assertFalse(probe(dict(self.conv,messages=self.conv['messages'][:1])))

    def test_revised_plot_must_support_the_omitted_subject_and_mark(self):
        q='我没说清，我指的其实是剖面图。该对着哪种线看？'
        statement='剖面图中的剖切线与测量方向垂直。'
        def locate(reply,passage):
            ctx=dict(self.conv,messages=[self.conv['messages'][0],dict(role='assistant',content=reply+' [E2]')])
            return review.clarified_sources(q,'剖面图中怎么对照测量方向？',ctx,[dict(self.e,text=passage)])
        self.assertIn('a',locate(statement,statement))
        self.assertFalse(locate(statement,'剖面图中的线表示样品表面随时间的变化。'))
        self.assertFalse(locate('图上只有仪表量程。',statement))
