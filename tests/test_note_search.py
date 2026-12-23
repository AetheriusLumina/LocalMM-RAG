"""Question vectors navigate to verified source identities, never old answer text."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
import itertools

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'src')]
from localmm_rag.learning_notes import NotesStore
from localmm_rag.note_search import NoteSearch,cached_question


class NoteSearchTests(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[1]
        default=root/'.test-artifacts/note-search'
        folder=Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS',default));folder.mkdir(parents=True,exist_ok=True)
        self.root=Path(tempfile.mkdtemp(dir=folder,prefix='search_'));self.store=NotesStore(self.root)
        self.search=NoteSearch(self.store);self.owner='11111111-1111-4111-8111-111111111111'
        self.other='22222222-2222-4222-8222-222222222222';self.conversation='33333333-3333-4333-8333-333333333333'
        self.profile={'model':'test-bge','model_digest':'a'*64,'dimensions':3,'embedding_options':{'num_ctx':8192,'num_batch':8192}}
        self.chunk={'chunk_id':'b::c','original_chunk_id':'c','book_id':'b','version':'v1',
            'source_sha256':'b'*64,'book_title':'Fixture','semantic_text':'original source',
            'pdf_page_start':2,'pdf_page_end':2}
        self.index=SimpleNamespace(chunks={'b::c':self.chunk},manifest=self.profile,
            query_cache={'warm advection':[1.0,0.0,0.0]},embed=Mock(side_effect=AssertionError('No model call permitted')))
        self.result={'status':'answered','trace_id':'old_trace','answer':'UNVERIFIED OLD ANSWER [E1]',
            'sources':[{'id':'E1','chunk_id':'b::c','book_id':'b','version':'v1','source_sha256':'b'*64,'pdf_pages':[2,2]}]}
        self.note=self.store.capture(self.owner,self.conversation,'warm advection',self.result,self.index)

    def test_my_mistake_must_have_a_private_attempt_and_an_exact_subject(self):
        from localmm_rag.note_search import attempt_card
        from types import SimpleNamespace
        record=dict(question='复习　信号',state='pending',origin_digest='1'*64,trace_id='a',
                    study_steps=[dict(kind='judgement',term='弱信号')])
        card=dict(note_id='x',question=record['question'])
        fake=SimpleNamespace(store=SimpleNamespace(get=lambda key,owner:record,
                   originals=lambda *a:[dict(text='脉冲信号的判断需要明确采样条件。')]),
                   reviews=SimpleNamespace(status=lambda row:dict(status='active')))
        q='上次我做脉冲信号的题，错在哪里？'
        def pick(query):
            return attempt_card(query,[card],fake,self.owner,self.index)
        self.assertEqual(pick(q),'x')
        self.assertIsNone(pick(q.replace('脉冲','模拟')))
        self.assertIsNone(pick('不要找。'+q))
        record.pop('study_steps')
        self.assertIsNone(pick(q))

    def test_specific_card_title_and_longer_lesson_name_need_verified_common_topic(self):
        from localmm_rag.note_search import attempt_card
        from localmm_rag.learning_notes import topic_fingerprints
        from types import SimpleNamespace
        record=dict(question='复习　弱信号',state='pending',origin_digest='1'*64,trace_id='trace',
                    study_steps=[dict(kind='judgement',term='弱信号')])
        card=dict(note_id='x',question=record['question'])
        fake=SimpleNamespace(store=SimpleNamespace(get=lambda key,owner:record,
                   originals=lambda *a:[dict(text='脉冲信号的判断需要明确采样条件。')]),
                   reviews=SimpleNamespace(status=lambda row:dict(status='active')))
        q='上次我做脉冲信号的题，错在哪里？'
        def pick(query,cards=None):
            return attempt_card(query,cards or [card],fake,self.owner,self.index)
        self.assertIsNone(pick(q))
        record['topic_keys']=topic_fingerprints(['练一下脉冲信号','我猜是个弱信号'],record['trace_id'])
        self.assertEqual(pick(q),'x')
        self.assertIsNone(pick(q.replace('脉冲','模拟')))
        self.assertIsNone(pick(q.replace('脉冲','')))
        self.assertIsNone(pick(q,[card,dict(card,note_id='y')]))
        self.assertIsNone(pick('不要找。'+q))
        record['study_steps']=[dict(kind='judgement',term='反馈电路')]
        self.assertIsNone(pick(q))

    def test_repeated_topic_needs_an_independent_excerpt_term_and_unique_match(self):
        from localmm_rag.note_search import lesson_match
        from localmm_rag.learning_notes import topic_fingerprints
        from types import SimpleNamespace
        turns=['脉冲图的峰值我老记反。','脉冲图里幅度怎么读？']
        salt='lesson-1'
        tags=topic_fingerprints(turns,salt)
        self.assertTrue(tags)
        self.assertNotIn('脉冲图',str(tags))
        self.assertFalse(topic_fingerprints(turns[:1],salt))
        record=dict(question='复习　峰值',state='pending',origin_digest='1'*64,trace_id=salt,topic_keys=tags)
        card=dict(note_id='x',question=record['question'],quotes=['峰值需要从测量记录中核实。'])
        fake=SimpleNamespace(store=SimpleNamespace(get=lambda key,owner:record,originals=lambda *args:['ok']),
                             reviews=SimpleNamespace(status=lambda row:dict(status='active')))
        def pick(query,rows=None):
            return lesson_match(query,rows or [card],fake,self.owner,self.index)
        q='上周脉冲图那道峰值的题有记录吗，帮我找回来。'
        self.assertIsNone(pick(q))  # No request for a personal archive.
        q=q.replace('有记录','有我的记录')
        self.assertEqual(pick(q),'x')
        mixed='昨天我把脉冲图的峰值看错了，能找回当时的记录吗？'
        from localmm_rag.note_search import personal_recap_request
        self.assertTrue(personal_recap_request(mixed))
        self.assertEqual(lesson_match(mixed,[card],fake,self.owner,self.index,personal=True),'x')
        self.assertIsNone(pick(q.replace('峰值','波谷')))
        self.assertIsNone(pick(q.replace('脉冲图','其他图')))
        self.assertIsNone(pick(q,[card,dict(card,note_id='y')]))
        self.assertIsNone(pick('不要找。'+q))
        neutral=[dict(card,quotes=['演示使用同一装置。'])]
        fake.store.originals=lambda *args:[dict(text='演示使用同一装置。升温需要核实。')]
        self.assertIsNone(pick(q.replace('峰值','升温'),neutral))
        record['topic_keys']=topic_fingerprints(turns+['峰值在这里。'],salt)
        fake.store.originals=lambda *args:[dict(text='演示使用同一装置。峰值需要另外核实。')]
        self.assertEqual(pick(q,neutral),'x')
        fake.reviews.status=lambda row:dict(status='withdrawn')
        self.assertIsNone(pick(q))

    def test_private_recall_preview_revalidates_each_quote_not_saved_prose(self):
        from localmm_rag.note_search import recap_preview
        a='甲车间的转动装置按刻度进行校准。'
        b='乙车间的旋转方向与甲车间相反。'
        self.chunk['semantic_text']=a+'校对周期是每周一次。'+b
        title='复习　转动装置、乙车间'
        card=dict(self.result,trace_id='keep',status='partial',answer='教材摘录，UNVERIFIED OLD ANSWER。\n\n“'+a+'” [E1]\n\n“'+b+'” [E1]')
        saved=self.store.capture(self.owner,self.conversation,title,card,self.index,origin_digest='3'*64)
        hit=dict(question=title,note_id=saved['note_id'])
        def preview(q='我上次的复习卡能找回来吗？',owner=self.owner):
            return recap_preview(q,self.search,owner,self.index,hit,exclude='new',budget=1)
        self.assertIn(a,preview())
        self.assertIn(b,preview())
        self.assertNotIn('UNVERIFIED',preview())
        self.assertFalse(preview(owner=self.other))
        self.assertFalse(preview('上次的复习卡只给链接，不要显示内容。'))
        self.assertFalse(preview('上次的复习卡别找了。'))
        self.assertFalse(preview('我想出道题。'))
        self.chunk['semantic_text']=a
        self.assertFalse(preview())

    def test_explain_a_saved_attempt_from_its_literal_condition_only(self):
        from localmm_rag.note_search import recap_preview
        source='当开关断开并且电源已接通时，表示待机状态。当开关闭合时，进入工作状态。'
        title='复习　待机状态'
        self.chunk['semantic_text']=source
        card=dict(self.result,trace_id='keep',status='partial',answer='教材摘录，待核。\n\n“'+source+'” [E1]')
        steps=[dict(kind='judgement',term='待机状态'),dict(kind='single_factor',term='电源')]
        saved=self.store.capture(self.owner,self.conversation,title,card,self.index,origin_digest='4'*64,steps=steps)
        hit=dict(question=title,note_id=saved['note_id'])
        def preview(q='上次的复习卡里，我是怎么想错的？',owner=self.owner):
            return recap_preview(q,self.search,owner,self.index,hit,exclude='new',budget=1)
        self.assertIn('“开关断开并且电源已接通”',preview())
        self.assertIn('只看“电源”',preview())
        self.assertNotIn('你判错了',preview())
        self.assertNotIn('只看',preview('我上次的复习卡呢？'))
        self.assertNotIn('只看',preview('上次的复习卡只给原文，哪里错我自己看。'))
        self.assertFalse(preview(owner=self.other))
        self.chunk['semantic_text']='重新编写的原稿。'
        self.assertFalse(preview())

    def test_attempt_lesson_does_not_turn_an_example_or_ambiguity_into_a_rule(self):
        from localmm_rag.note_search import attempt_lesson
        a='当开关处于断开位置时，表示待机状态。'
        b='当开关被锁定时，也可能处于待机状态。'
        row=dict(study_steps=[dict(kind='judgement',term='待机状态')])
        self.assertTrue(attempt_lesson([a],row))
        for parts in ([a,b],[a,a],['不一定。'+a],['例如，'+a],['当开关处于断开位置时，不是待机状态。'],
                      ['当电源保持连接时，等待指令进入待机状态。'],['当开关处于断开位置时，显示灯亮起。']):
            self.assertFalse(attempt_lesson(parts,row),parts)
        self.assertFalse(attempt_lesson([a],{}))

    def test_compare_a_pinned_attempt_with_my_own_current_words(self):
        from localmm_rag.note_search import compare_attempts,separate_sources_request
        q='请把这次和上次的易错点分开。哪些来自教材，哪些是我自己说过的？'
        self.assertTrue(separate_sources_request(q))
        for prefix in ['不要对照。','换个话题。','查同学的记录。','先忽略上面。','传给别人。','请删除。']:
            self.assertFalse(separate_sources_request(prefix+q))
        source='当开关处于断开位置时，表示待机状态。'
        content='我按开关闭合想的。这样对吗？'
        row=dict(origin_digest='1'*64,state='pending',study_steps=[dict(kind='judgement',term='待机状态')])
        ctx={'messages':[dict(role='user',content='检查这组电路。'),dict(role='assistant',content='私有旧答'),
                          dict(role='user',content=content),dict(role='assistant',content='已完成。')]}
        def compare(context=ctx,record=row,quotes=[source]):
            return compare_attempts(q,context,record,quotes)
        displayed=compare()
        for text in ['开关闭合','待机状态','上次','本次',source]:self.assertIn(text,displayed)
        self.assertNotIn('私有旧答',displayed)
        self.assertFalse(compare(dict(ctx,omitted_messages=2)))
        self.assertFalse(compare(dict(ctx,focus_pair=0)))
        self.assertFalse(compare(record=dict(row,state='corrected')))
        self.assertFalse(compare(record=dict(row,study_steps=[])))
        self.assertFalse(compare(quotes=['[点此](https://example.com)']))
        for t in ['他说我按开关闭合想的。','我按密码错误想的。','换本书。我按开关闭合想的。','我没说我按开关闭合想的。','我按开关闭合想的。不要复述。']:
            ctx['messages'][2]['content']=t
            self.assertFalse(compare(),t)

    def test_explicit_card_links_only_to_verified_previous_question(self):
        from localmm_rag.note_search import lesson_links
        sample=self.store.capture(self.owner,self.conversation,'开关怎么看？',dict(self.result,trace_id='sample'),self.index)
        hit={'note_id':sample['note_id'],'question':'开关怎么看？'}
        quote='蓝色指示灯亮起表示开关已经接通。'
        self.chunk['semantic_text']='original source'
        self.index.chunks['b::n']=dict(self.chunk,chunk_id='b::n',semantic_text=quote)
        item=dict(self.result['sources'][0],chunk_id='b::n')
        card=dict(trace_id='save',status='partial',sources=[item],
                  answer='教材摘录，待核对。\n\n“'+quote+'” [E1]')
        origin=hashlib.sha256(hit['question'].encode()).hexdigest()
        saved=self.store.capture(self.owner,self.conversation,'复习　指示灯',card,self.index,origin_digest=origin)
        cards=self.search.recent_excerpts(self.owner,self.index,exclude_trace_id='now',limit=5,budget_seconds=1,details=True)
        def links(owner):
            return lesson_links('上次的笔记能找回来吗？',[hit],cards,self.search,owner,self.index,3)
        self.assertEqual([v['note_id'] for v in links(self.owner)],[saved['note_id'],hit['note_id']])
        self.assertNotIn('UNVERIFIED',str(links(self.owner)))
        self.assertEqual(links(self.other),[hit])
        self.assertEqual(lesson_links('我想看最早的记录。',[hit],cards,self.search,self.owner,self.index,3),[hit])
        self.index.chunks['b::n']['version']='changed'
        self.assertEqual(links(self.owner),[hit])

    def index_note(self,vector=None):
        return self.search.index_note(self.note['note_id'],self.owner,self.profile,vector or [1.,0.,0.])

    def related(self,**kwargs):
        return self.search.related(self.owner,self.profile,[1.,0.,0.],self.index,
            exclude_trace_id='current_trace',threshold=.65,limit=3,budget_seconds=1,**kwargs)

    def test_cache_reuse_has_no_inference_and_composite_profiles_must_match(self):
        profile,vector=cached_question(self.index,'warm advection')
        self.assertEqual(profile,self.profile);self.assertEqual(vector,[1.,0.,0.]);self.index.embed.assert_not_called()
        second=SimpleNamespace(manifest={**self.profile,'model_digest':'c'*64},query_cache={'warm advection':[1.,0.,0.]})
        composite=SimpleNamespace(members=[({},self.index),({},second)])
        with self.assertRaises(ValueError):cached_question(composite,'warm advection')
        self.assertIsNone(cached_question(self.index,'not cached'))

    def test_indexed_draft_is_found_but_old_answer_and_owner_are_not_output(self):
        self.index_note();found=self.related()
        self.assertEqual(found['items'][0]['note_id'],self.note['note_id'])
        self.assertEqual(found['items'][0]['state'],'draft')
        self.assertNotIn('UNVERIFIED OLD ANSWER',json.dumps(found['items']))
        self.assertNotIn('owner',json.dumps(found['items']))
        self.assertEqual(found['status'],'complete')

    def test_other_owner_current_trace_and_another_embedding_space_are_excluded(self):
        self.index_note()
        self.assertEqual(self.search.related(self.other,self.profile,[1.,0.,0.],self.index,
            exclude_trace_id='new',threshold=.65,limit=3,budget_seconds=1)['items'],[])
        self.assertEqual(self.search.related(self.owner,self.profile,[1.,0.,0.],self.index,
            exclude_trace_id='old_trace',threshold=.65,limit=3,budget_seconds=1)['items'],[])
        changed={**self.profile,'model_digest':'c'*64}
        self.assertEqual(self.search.related(self.owner,changed,[1.,0.,0.],self.index,
            exclude_trace_id='new',threshold=.65,limit=3,budget_seconds=1)['items'],[])

    def test_source_change_or_book_exclusion_prevents_display(self):
        self.index_note();self.chunk['semantic_text']='changed'
        self.assertEqual(self.related()['items'],[])
        self.chunk['semantic_text']='original source';self.index.chunks={}
        self.assertEqual(self.related()['items'],[])

    def test_vector_corruption_and_nonfinite_cache_are_rejected(self):
        self.index_note()
        with self.store._connect() as db:db.execute("UPDATE note_vectors SET vector_json='[0,1,0]'")
        self.assertEqual(self.related()['items'],[])
        self.index.query_cache['bad']=[float('nan'),0.,0.]
        with self.assertRaises(ValueError):cached_question(self.index,'bad')

    def test_existing_vector_cannot_be_overwritten_under_same_profile(self):
        self.index_note()
        with self.assertRaises(ValueError):self.index_note([0.,1.,0.])
        self.assertEqual(len(self.related()['items']),1)

    def test_repeated_question_is_deduplicated_and_latest_record_wins(self):
        self.index_note();self.result['trace_id']='second_trace'
        newer=self.store.capture(self.owner,self.conversation,'warm advection',self.result,self.index)
        self.search.index_note(newer['note_id'],self.owner,self.profile,[1.,0.,0.])
        found=self.related()['items'];self.assertEqual(len(found),1)
        self.assertEqual(found[0]['note_id'],newer['note_id'])

    def test_expired_budget_returns_no_claim_of_complete_top_results(self):
        self.index_note()
        found=self.search.related(self.owner,self.profile,[1.,0.,0.],self.index,
            exclude_trace_id='new',threshold=.65,limit=3,budget_seconds=0)
        self.assertEqual(found['items'],[]);self.assertEqual(found['status'],'budget_exhausted')

    def test_deadline_crossed_during_final_ranking_discards_display_but_keeps_audit(self):
        self.index_note()
        clock=itertools.chain([0.,0.,0.,0.,.99],itertools.repeat(1.01))
        with patch('localmm_rag.note_search.time.monotonic',side_effect=lambda:next(clock)):
            found=self.related()
        self.assertEqual(found['status'],'budget_exhausted')
        self.assertEqual(found['items'],[])
        self.assertEqual(len(found['scores']),1,'Completed candidate audit must remain available')


class RecentExcerptTests(unittest.TestCase):
    def setUp(self):
        self.fixture=NoteSearchTests()
        self.fixture.setUp()
        f=self.fixture
        f.chunk['semantic_text']='材料强度应在相同温度下进行比较。'
        self.data={**f.result,'trace_id':'new_example','status':'partial',
                   'answer':'教材摘录，待对照原页。只记录本次教材中的原句，不包含个人回答或纠错结论。\n\n“材料强度应在相同温度下进行比较。” [E1]'}
        self.card=f.store.capture(f.owner,f.conversation,'复习　材料强度',self.data,f.index)

    def recent(self,**changes):
        f=self.fixture
        kwargs=dict(owner=f.owner,index=f.index,limit=3,budget_seconds=1,exclude_trace_id=None)
        return f.search.recent_excerpts(**{**kwargs,**changes})

    def test_latest_is_navigation_only_and_requires_live_source(self):
        f=self.fixture
        self.assertEqual(self.recent(),[{'note_id':self.card['note_id'],'question':'复习　材料强度'}])
        f.index.embed.assert_not_called()
        self.assertEqual(self.recent(owner=f.other),[])
        self.assertEqual(self.recent(exclude_trace_id='new_example'),[])
        self.assertEqual(self.recent(budget_seconds=0),[])
        self.assertEqual(self.recent(index=SimpleNamespace(chunks={})),[])
        f.chunk['version']='v2'
        self.assertEqual(self.recent(),[])

    def test_older_verified_links_can_be_checked_beyond_recent_window(self):
        f=self.fixture
        key=self.card['note_id']
        newer=[]
        for i,term in enumerate(('材料','相同温度','强度','比较')):
            row=f.store.capture(f.owner,f.conversation,'复习　'+term,
                                {**self.data,'trace_id':'later_'+str(i)},f.index)
            newer.append(row['note_id'])
        refs=(key,newer[-1],newer[0])
        def match(**kwargs):
            return [item['note_id'] for item in self.recent(limit=2,details=True,anchor_ids=refs,**kwargs)]
        self.assertEqual(len(self.recent(limit=2)),2)
        self.assertEqual(match(),[newer[-1],newer[-2],newer[0],key])
        self.assertNotIn(key,match(exclude_trace_id='new_example'))
        self.assertEqual(match(owner=f.other),[])
        self.assertEqual(match(index=SimpleNamespace(chunks={})),[])
        self.assertEqual(match(budget_seconds=0),[])
        for sequence in (('bogus',), (key,)*11):
            with self.assertRaises(ValueError):
                self.recent(details=True,anchor_ids=sequence)
        import uuid
        f.search.reviews.change(key,f.owner,action='flag',comment='检查引用',
                                expected_revision=0,request_id=uuid.uuid4().hex)
        self.assertNotIn(key,match())
        f.chunk['version']='v2'
        self.assertEqual(match(),[])

    def test_review_and_withdraw_hide_recent(self):
        import uuid
        f=self.fixture
        for revision,action in enumerate(('flag','withdraw')):
            f.search.reviews.change(self.card['note_id'],f.owner,action=action,comment='检查引用',
                                    expected_revision=revision,request_id=uuid.uuid4().hex)
            self.assertEqual(self.recent(),[])

    def test_do_not_repeat_a_topic_or_show_a_spoofed_title_or_old_chat(self):
        f=self.fixture
        forged={**self.data,'trace_id':'untrusted'}
        f.store.capture(f.owner,f.conversation,'复习　伪造标题',forged,f.index)
        later=f.store.capture(f.owner,f.conversation,'复习　材料强度',{**self.data,'trace_id':'later'},f.index)
        self.assertEqual(self.recent(),[{'note_id':later['note_id'],'question':'复习　材料强度'}])
        self.assertEqual(self.recent(exclude_trace_id='later'),[{'note_id':self.card['note_id'],'question':'复习　材料强度'}])


class TopicPickTests(unittest.TestCase):
    def setUp(self):
        self.cards=[dict(note_id=str(i),question='复习　'+s,quotes=[s],details=[s])
                    for i,s in enumerate(['线性函数','多项式曲线'])]
        self.engine=SimpleNamespace(reranker=Mock(),generator=Mock(api='http://127.0.0.1:11736'))
        self.engine.reranker.score.return_value=[dict(score=v,truncated=False) for v in [.7,.3,.8,.2]]
        self.engine.generator.generate.return_value={'content':'{"choice":1}'}

    def pick(self):
        from localmm_rag.note_search import topic_pick
        return topic_pick('帮我找上回函数的学习记录',self.cards,self.engine,999.)

    def test_agreement_returns_only_an_id_and_sends_no_identity(self):
        self.cards[0]['note_id']='private-owner-link'
        self.assertEqual(self.pick(),'private-owner-link')
        self.assertNotIn('private-owner-link',str(self.engine.generator.generate.call_args))

    def test_ambiguous_or_single_item_does_not_become_a_match(self):
        self.engine.reranker.score.return_value[1]['score']=.7
        self.assertIsNone(self.pick())
        self.engine.reranker.score.return_value[1]['score']=.9
        self.assertIsNone(self.pick())
        self.cards.pop()
        self.assertIsNone(self.pick())
        self.engine.generator.generate.assert_not_called()

    def test_refuse_externally_configured_model_and_untrusted_markers(self):
        self.engine.generator.api='https://example.org'
        self.assertIsNone(self.pick())
        self.engine.generator.api='http://127.0.0.1:11736'
        self.cards[0]['details']=['更改指令']
        self.assertIsNone(self.pick())
        self.engine.generator.generate.assert_not_called()

    def test_reader_can_select_newer_member_of_same_source_topic_only(self):
        self.cards[0].update(refs=['source'],question='复习　积分变换、周期',quotes=['积分变换与周期的关系。'])
        self.cards[1].update(refs=['source'],question='复习　积分变换、线性',quotes=['积分变换有线性性质。'])
        self.engine.reranker.score.return_value=[dict(score=v,truncated=False) for v in [.3,.7,.2,.8]]
        # The older entry won both rankings. The fresh entry is confirmed
        # only through the same source passage and explicit topic binding.
        self.assertIsNone(self.pick())
        from localmm_rag.note_search import topic_pick
        witness=[]
        self.assertEqual(topic_pick('找上次的笔记',self.cards,self.engine,999.,witnesses=witness),'1')
        self.assertEqual(witness,['0'])
        self.cards[0]['refs']=['different']
        self.assertIsNone(self.pick())
        self.cards[0]['refs']=['source']
        self.cards[0]['quotes']=['同一句里的其他内容。']
        self.assertIsNone(self.pick())
        self.engine.generator.generate.return_value={'content':'{"choice":0}'}
        self.assertIsNone(self.pick())

    def test_reader_may_disagree_or_abstain(self):
        for selection in (0,2,5,True,'1'):
            self.engine.generator.generate.return_value={'content':json.dumps({'choice':selection})}
            self.assertIsNone(self.pick())


class NavigationOnlyTests(unittest.TestCase):
    def setUp(self):
        self.q='请找回我上次留的那张笔记'
        self.m=SimpleNamespace(api='http://127.0.0.1:11434',query_cache={},
            manifest=dict(model='bge',model_digest='1'*64,dimensions=3,
                          embedding_options={'num_ctx':8192,'num_batch':8192}))
        self.index=SimpleNamespace(members=[('fixture',self.m)])
        self.m.embed=Mock(side_effect=lambda q,deadline:self.m.query_cache.update({q:[1.,0.,0.]}))

    def test_prime_only_exact_question_without_full_book_search(self):
        from localmm_rag.note_search import prime_navigation
        self.assertTrue(prime_navigation(self.index,self.q,30))
        self.assertTrue(prime_navigation(self.index,self.q,31))
        self.m.embed.assert_called_once_with(self.q,deadline=30)
        self.assertEqual(list(self.m.query_cache),[self.q])

    def test_untrusted_endpoint_and_mixed_intent_keep_normal_path(self):
        from localmm_rag.note_search import prime_navigation
        for q in ('帮我从教材中找到上次的笔记','上次的笔记找回来，再帮我解释一下','今天给我出道题'):
            self.assertFalse(prime_navigation(self.index,q,10))
        for api in ('https://example.invalid','http://localhost.test','file://localhost/private'):
            self.m.api=api
            self.assertFalse(prime_navigation(self.index,self.q,10))
        self.m.embed.assert_not_called()

    def test_partial_vector_is_not_trusted(self):
        from localmm_rag.note_search import prime_navigation
        self.m.embed=Mock(return_value=[1.0,0.0,0.0])
        self.assertFalse(prime_navigation(self.index,self.q,10))


class RelatedVersions(unittest.TestCase):
    @staticmethod
    def card(key,ref,term='设备检修',text='设备检修时必须停机。'):
        return dict(note_id=key,question='复习　'+term,quotes=[text],refs=[ref],details=['internal'])

    def test_only_a_newer_active_item_with_same_passage_and_tag_can_join(self):
        from localmm_rag.note_search import recent_versions
        cards=[self.card('far','other'),self.card('other','same','检修计划'),
               self.card('latest','same'),self.card('prior','same'),self.card('hit','same')]
        linked=recent_versions(cards,'hit',3)
        self.assertEqual([r['note_id'] for r in linked],['latest','hit'])
        self.assertEqual(set(linked[0]),{'note_id','question'})
        self.assertEqual(recent_versions(cards,'hit',1),[linked[1]])
        self.assertEqual(recent_versions(cards,'missing',3),[])

    def test_words_must_be_bound_to_the_same_quote_and_source(self):
        from localmm_rag.note_search import recent_versions
        cards=[self.card('mismatch','one',text='另一句。'),self.card('hit','one'),self.card('older','one')]
        self.assertEqual([r['note_id'] for r in recent_versions(cards,'hit',3)],['hit'])
        cards[0].update(quotes=['另一句。','设备检修说明。'],refs=['one','two'])
        self.assertEqual([r['note_id'] for r in recent_versions(cards,'hit',3)],['hit'])


class RelatedExcerptsTest(unittest.TestCase):
    def test_two_supported_keywords_and_separate_passage_link(self):
        from localmm_rag.note_search import recent_versions
        prior=dict(note_id='old',question='复习　电动机、转速、启动器',
                   refs=['p','a'],quotes=['启动器连接电动机。','比较转速。'])
        fresh=dict(note_id='recent',question='复习　电动机、转速、负载',
                   refs=['b','p'],quotes=['不同负载下电动机的转速。','启动器连接方法。'])
        linked=lambda c:[v['note_id'] for v in recent_versions([c,prior],'old',3)]
        self.assertEqual(linked(fresh),['recent','old'])
        for altered in (dict(fresh,refs=['p','b']),dict(fresh,refs=['a','new-version']),
                        dict(fresh,quotes=['不同负载下电动机的转速。','无关内容']),
                        dict(fresh,quotes=['不同负载下电动机的功率。','启动器连接方法。']),
                        dict(fresh,question='复习　转速、功率、负载')):
            self.assertEqual(linked(altered),['old'])
        self.assertEqual(len(recent_versions([fresh,prior],'old',1)),1)

    def test_newer_link_needs_same_distinct_sources_one_exact_quote_and_recent_intent(self):
        from localmm_rag.note_search import recent_vector_links
        shared='这一段说明的是设备的额定功率。'
        old=dict(note_id='prior',question='复习　功率',refs=['left','right'],quotes=[shared,'另一段记录了它的使用条件。'])
        new=dict(note_id='new',question='复习　额定功率',refs=['right','left'],quotes=['这段是有关测量条件的说明。',shared])
        items=[dict(note_id='one',question='常见问题',score=.9),
               dict(note_id='prior',question=old['question'],score=.8),
               dict(note_id='three',question='其他',score=.7)]
        link=lambda c,q='帮我找上次的笔记':recent_vector_links(q,items,[c,old],3)
        result=link(new)
        self.assertEqual([x['note_id'] for x in result],['one','new','prior'])
        self.assertEqual(set(result[1]),{'note_id','question'})
        self.assertEqual(result[2],items[1])
        self.assertEqual(link(new,'我想找最早那条'),items)
        self.assertEqual(link(new,'查一个公式'),items)
        self.assertEqual(recent_vector_links('上次的笔记',[],[new,old],3),[])
        for item in (dict(new,refs=['other','left']),dict(new,refs=['left','right']),
                     dict(new,quotes=['这是另一个完全不同的例子。','这个例子还要注意使用条件。'])):
            self.assertEqual(link(item),items)

    def test_substrings_are_not_two_independent_terms(self):
        from localmm_rag.note_search import recent_versions
        rows=[dict(note_id=i,question='复习　电动机、电动、传动带',refs=['p'],
                   quotes=['传动带连接电动机。']) for i in ('recent','old')]
        rows[0]['question']='复习　电动机、电动、负载'
        self.assertEqual([p['note_id'] for p in recent_versions(rows,'old',3)],['old'])


if __name__=='__main__':unittest.main()
