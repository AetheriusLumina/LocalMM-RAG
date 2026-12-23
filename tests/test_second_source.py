"""Unseen discipline checks for follow-up coverage and local practice."""
import unittest
from localmm_rag import source_review, vision


class FollowUpCoverage(unittest.TestCase):
    def test_cross_source_renewed_focus(self):
        original='我又找了一本，前面的说法和材料形变的解释能一起用吗？'
        resolved='测量桥梁承重变化时所用的标尺和材料形变的解释能一起用吗？'
        def row(ref,rank,text,score,extra=False):
            return (score,dict(book_ref=ref,chunk_id=rank,content_type='text'),text,5,extra,[])
        rows=[row('A','design','测量桥梁承重变化时使用的标尺有两种。',60),
              row('B','noise','测量桥梁承重变化时要核对编号。',21,True),
              row('B','drift','这份材料以表格解释形变。',15),
              row('B','link','桥梁承重增加会引起材料形变，变化量受温度影响。',13)]
        focus=source_review.renewed_focus
        self.assertEqual(focus(original,resolved,rows,19),{'link'})
        self.assertFalse(focus(original,None,rows,19))
        self.assertFalse(focus(original,resolved,rows[1:],19))
        self.assertFalse(focus(original,resolved,rows[:-1],19))
        rows[-1][1]['source_scope']='temporary_document'
        self.assertFalse(focus(original,resolved,rows,19))

    def test_exercise_recovery_uses_only_visible_regions(self):
        assets=[dict(sha256=x,evidence_ids=['E'+x],region=[1,2,80,90]) for x in '12']
        raw=dict(visible=[True,True],task='看图一，记录支座的位置。再看图二，比较两个支座的形状。')
        quiz=vision.region_practice
        question='帮我出一道需要对照两张图的练习。'
        task=quiz(question,raw,assets)
        self.assertEqual(task['evidence_ids'],['E1','E2'])
        self.assertIn('图二',task['answer'])
        self.assertNotIn('支座',task['answer'])
        for bad in (dict(raw,visible=[True,False]),dict(raw,task=''),dict(raw,task='图一支座的答案是三。图二呢？')):
            self.assertIsNone(quiz(question,bad,assets))
        self.assertIsNone(quiz(question,raw,assets[:1]*2))
        self.assertIsNone(quiz(question,raw,[dict(a,region=None) for a in assets]))
        self.assertIsNone(quiz('给我一题计算两张图的差值。',raw,assets))

    def test_referenced_diagram_beats_text_only_section_in_this_edition(self):
        from localmm_rag.study_task import page_for_reading
        rows=[dict(book_ref='r',version='v1',chunk_id='paragraph',pdf_pages=[4,4],text='齿轮和齿条是两种传动元件，齿轮和齿条可以配合使用。'),
              dict(book_ref='r',version='v1',chunk_id='caption',pdf_pages=[6,6],text='传动部分如图 1.2 所示，可见齿轮和齿条的连接。')]
        c=dict(book_ref='r',version='v1',pdf_page_start=6,pdf_page_end=6,heading_path=['传动','结构'])
        section=dict(c,chunk_id='caption',content_type='text')
        picture=dict(c,chunk_id='asset',content_type='image',image_paths=['asset'])
        def choose(figure):
            return page_for_reading(rows,{'r':{'kind':'pdf'}},[],'齿轮和齿条在图里怎么区分？',
                chunks=[section,figure])
        self.assertEqual(choose(picture),[('r',6)])
        self.assertEqual(choose(dict(picture,heading_path=['传动','其他'])),[('r',4)])
        self.assertEqual(choose(dict(picture,version='v0')),[('r',4)])
        self.assertEqual(choose(dict(picture,source_scope='temporary_document')),[('r',4)])

    def test_unrequested_page_and_title_do_not_steer_follow_up(self):
        from localmm_rag.conversation import restore_locator
        context=dict(messages=[dict(role='user',content='这张电路图里的符号是做什么用的？')])
        live='那个符号的位置和读法分别在哪？'
        self.assertEqual(restore_locator(live,'在《电路入门》第218页的电路图中，符号的读法在哪？',context),'在电路图中，符号的读法在哪？')
        specified='在《指定书》第 2 页里查。'
        self.assertEqual(restore_locator(specified,specified,context),specified)
        unmarked='请给出测量值 218 的单位。'
        self.assertEqual(restore_locator(live,unmarked,context),unmarked)
        self.assertEqual(restore_locator(live,'在第 9 页找符号',dict(messages=[dict(role='user',content='第9页')])),'在第 9 页找符号')

    def test_same_section_can_recover_a_unique_missing_definition(self):
        from localmm_rag.study_task import location_rule
        def row(key,page,header,content):
            return dict(book_ref='r',version='v1',source_sha256='a'*64,chunk_id=key,heading_path=[header],
                        semantic_text=content,content_type='text',pdf_page_start=page,pdf_page_end=page)
        data={'reference':row('reference',5,'1.2 图示','格式如图1.2。'),
              'figure':dict(row('figure',6,'示例',''),content_type='image'),
              'note':row('note',7,'读法','星形标志代表测量开始时的高度。'),
              'new':row('new',8,'1.3 机械','星形标志表示停止位置。')}
        r=dict(visual_target=dict(chunk_id='figure',reason='continued_layout_candidate'),
               selected_ids=['reference'],original_order=['reference','new'])
        q='星形标志的读法和位置分别在哪儿？'
        self.assertEqual(location_rule(q,r,data)['id'],'note')
        self.assertIsNone(location_rule(q,r,dict(data,note=dict(data['note'],version='v0'))))
        self.assertIsNone(location_rule(q,r,dict(data,other=row('other',7,'其他','星形标志代表测量结束时的高度。'))))

    def test_local_shape_finds_reference_without_guessing_a_field(self):
        import io
        from PIL import Image,ImageDraw
        from localmm_rag.vision import reference_geometry
        def diagram(centres):
            page=Image.new('L',(320,260),230)
            pen=ImageDraw.Draw(page)
            for x,y in centres:
                pen.ellipse((x-21,y-21,x+21,y+21),outline=52,width=5)
                pen.line((x,y+21,x,y+68),fill=52,width=4)
            pen.rectangle((225,117,255,135),fill=44)
            pen.rectangle((206,53,218,76),fill=46)
            out=io.BytesIO()
            page.save(out,format='PNG')
            return out.getvalue()
        detected=reference_geometry(diagram([(140,130)]),'右边')
        self.assertIsNotNone(detected)
        self.assertTrue(detected['aligned'])
        self.assertTrue(detected['above'])
        self.assertFalse(detected['below'])
        self.assertIsNone(reference_geometry(diagram([]),'右边'))
        self.assertIsNone(reference_geometry(diagram([(97,130),(160,130)]),'右边'))
        self.assertIsNone(reference_geometry(diagram([(140,130)]),'内部'))
        self.assertIsNone(reference_geometry(b'bad','右边'))

    def test_same_key_variants_and_code_questions(self):
        from localmm_rag.study_task import link_field_readout
        field=('RRR——选定电阻，以数字表示，以欧姆为单位。最后一位为小数。\n'
               'RR——过去四小时电阻变量，即两次读数的差值，按单位记录。')
        data=dict(book_ref='r',version='v1',chunk_id='source',content_type='text',
                  pdf_page_start=5,pdf_page_end=5,semantic_text=field)
        q='电路图旁边的数字，哪个是电阻？'
        changed='如果那个位置填的是235，应该怎么读？'
        def test(ask,history,entry):
            r=dict(selected_ids=['intro'],original_order=['intro','source'])
            link_field_readout(r,{'r':{}},{'source':entry},ask,history)
            return r.get('field_readout')
        self.assertFalse(test(q,[],data)['text_only'])
        self.assertTrue(test(changed,[q],data)['text_only'])
        self.assertFalse(test(changed,[q],dict(data,book_ref='s')))
        self.assertFalse(test(changed,[q],dict(data,source_scope='temporary_document')))
        self.assertFalse(test('换个问题，那个位置填的是235，应该怎么读？',[q],data))
        self.assertFalse(test(changed,[],data))
        self.assertFalse(test('这张截图里面填的是什么？',[q],data))

    def test_decode_only_known_math_inside_local_claims(self):
        from localmm_rag.local_answer import parse_local_claims, canonical_answer
        import json
        valid=dict(status='answered',claims=[dict(text=r'变化率 $\frac{\partial a}{\partial b}$。',evidence_ids=['E1'])])
        wire=json.dumps(valid,ensure_ascii=False)
        self.assertEqual(parse_local_claims(wire),(valid,0))
        broken=wire.replace('\\\\','\\')
        fixed,count=parse_local_claims(broken)
        self.assertEqual(fixed,valid)
        self.assertEqual(count,3)
        with self.assertRaises(ValueError):canonical_answer(fixed,['E2'])
        for bad in (broken[:-1],broken.replace('partial','private'),broken.replace('text','another'),
                    broken.replace('E1',r'E\partial'),broken.replace('$','')):
            with self.assertRaises(ValueError):parse_local_claims(bad)

    def test_reopening_table_uses_selected_edition_only(self):
        from localmm_rag.range_table import eligible_grids
        e=dict(book_ref='r',version='v1',content_type='table',source_kind='pdf',source_sha256='a'*64)
        chunks={key:dict(value,chunk_id=key) for key,value in {
            'found':e,'other':dict(e,book_ref='s'),'prior':dict(e,version='v0'),
            'draft':dict(e,source_scope='temporary_document'),'changed':dict(e,source_sha256='b'*64),
            'unlisted':dict(e,book_ref='x')}.items()}
        active=dict(e,content_type='text')
        self.assertEqual(eligible_grids([active],chunks),[chunks['found']])
        self.assertFalse(eligible_grids([],chunks))
