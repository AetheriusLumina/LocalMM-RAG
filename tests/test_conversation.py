"""Conversation is intent context; old assistant text is never new evidence."""
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))

class ConversationTests(unittest.TestCase):
    def module(self):
        import importlib.util
        self.assertIsNotNone(importlib.util.find_spec('localmm_rag.conversation'))
        from localmm_rag import conversation
        return conversation

    def context(self):
        return {'messages':[{'role':'user','content':'什么是冷锋？'},
            {'role':'assistant','content':'旧解释可能错误，只作对话记录。'}],'omitted_messages':0}

    def test_explanation_cannot_revert_to_a_previous_classification(self):
        mod=self.module()
        history=dict(messages=[dict(role='user',content='换成3分钟，18件在哪一档？'),
                               dict(role='assistant',content='尚待核对')])
        query='我想解释这次电机为什么停了，指示灯在闪，能说明吗？'
        self.assertEqual(mod._intent_guard(query,'3分钟内18件，等级会变吗？',history,[]),'explanation_lost')
        self.assertIsNone(mod._intent_guard(query,'设备停止运行的原因能由指示灯闪烁判定吗？',history,[]))
        self.assertIsNone(mod._intent_guard('为什么呢？','刚才的结果为何不同？',history,[]))
        self.assertIsNone(mod._intent_guard('问下计算出的含义','3分钟总量这个数字的意义是什么？',history,[]))
        self.assertIsNone(mod._intent_guard('档次为什么会发生改变？','3分钟怎么定档，依据是什么？',history,[]))

    def test_unconfirmed_reply_cannot_supply_unrequested_data(self):
        m=self.module()
        context=self.context()
        context['messages'][1]['content']='本地草稿有尚未核实的证据对应或条件，以下内容待复核。只有 67 个。'
        def model(system,user,**kw):
            history=json.loads(user)['history']['messages']
            self.assertNotIn('67',history[-1]['content'])
            return {'content':json.dumps({'action':'resolved','query':'把67和35相加是多少？','reason':'猜测'})}
        audit={}
        current='我改成35了，先只给一个提示。'
        self.assertEqual(m.resolve_question(current,context,SimpleNamespace(generate=model),audit),current)
        self.assertIn('rewrite_guard',audit['conversation'])

    def test_practice_mode_survives_a_rewrite_even_without_numbers(self):
        m=self.module()
        rewrite='上一道作业的详细解法是什么？'
        generator=SimpleNamespace(generate=lambda *a,**kw:{'content':json.dumps({'action':'resolved','query':rewrite,'reason':'练习'})})
        for q in ['让我自己算，先不要讲答案。','能再出一道类似的练习吗？','只给我提示，不要把结果写出来。']:
            self.assertEqual(m.resolve_question(q,self.context(),generator,{}),q)

    def test_recheck_can_see_the_disputed_draft_but_not_treat_it_as_evidence(self):
        m=self.module()
        ctx=self.context()
        ctx['messages'][1]['content']='以下内容待复核。记录是67。'
        def model(system,user,**kw):
            self.assertIn('67',json.loads(user)['history']['messages'][-1]['content'])
            return {'content':json.dumps({'action':'resolved','query':'上次说有67个，有依据吗？','reason':'核对'})}
        self.assertIn('67',m.resolve_question('你刚才说的数字有依据吗？',ctx,SimpleNamespace(generate=model),{}))

    def test_replaced_pair_is_not_reintroduced_after_a_nonanswer(self):
        ctx={'messages':[
            {'role':'user','content':'两个容器分别装 15 和 25 升，怎么比较？'},
            {'role':'assistant','content':'旧条件下是 15 和 25。'},
            {'role':'user','content':'改用 20 和 35 升。'},
            {'role':'assistant','content':'[未得到可用答复，仅保留用户问题。]'}], 'omitted_messages':0}
        def model(system,user,**kw):
            data=json.loads(user)
            self.assertIn('20 和 35',str(data))
            self.assertNotIn('15',str(data['history']))
            return {'content':json.dumps({'action':'resolved','query':'两个容器 15 和 25 升，怎么复算？','reason':'旧数据'})}
        audit={}
        self.assertIsNone(self.module().resolve_question('这两个怎么复算？',ctx,SimpleNamespace(generate=model),audit))
        self.assertIn('15',ctx['messages'][0]['content'])
        self.assertEqual(audit['conversation']['rewrite_guard'],'superseded_inputs')

    def test_explicit_selection_and_comparison_keep_the_originals(self):
        ctx={'messages':[
            {'role':'user','content':'两个容器原有 15 和 25 升。'},
            {'role':'assistant','content':'原条件。'},
            {'role':'user','content':'改用 20 和 35 升。'},
            {'role':'assistant','content':'后来的条件。'}], 'omitted_messages':0}
        def model(system,user,**kw):
            self.assertIn('15',user)
            return {'content':json.dumps({'action':'resolved','query':'原有 15 和 25 升，怎么复算？','reason':'对照'})}
        for q,c in [('和之前的数值相比差多少？',ctx),('这两个怎么复算？',dict(ctx,focus_pair=0))]:
            self.assertIn('15',self.module().resolve_question(q,c,SimpleNamespace(generate=model),{}))

    def test_feedback_request_cannot_be_converted_to_a_solution(self):
        ctx=self.context()
        def model(system,user,**kw):
            return {'content':json.dumps({'action':'resolved','query':'给出正确步骤。','reason':'猜测'})}
        q='我哪一步有问题？先让我自己改。'
        self.assertEqual(self.module().resolve_question(q,ctx,SimpleNamespace(generate=model),{}),q)

    def test_recover_the_exercise_topic_locally_after_a_lost_learning_request(self):
        m=self.module()
        q='我想先自己算，只给我提示。'
        for original,expected in [('我想练习圆周率。请示范一遍。','圆周率'),
                                  ('先教我画散点图，给一个例子。','散点图'),
                                  ('我想自己先学习线性回归。','线性回归'),
                                  ('我想试着练习积分换元。','积分换元'),
                                  ('这是我的笔记，给一个例子。',None)]:
            ctx=self.context()
            ctx['messages'][0]['content']=original
            generator=SimpleNamespace(generate=lambda *a,**kw:{'content':json.dumps({
                'action':'resolved','query':'给出全部答案。','reason':'练习'})})
            trace={}
            self.assertEqual(m.resolve_question(q,ctx,generator,trace),q)
            self.assertEqual(trace['conversation'].get('local_practice_topic'),expected)
            self.assertIsNone(m.practice_topic('换个话题，只给我提示。',ctx))

    def test_empty_context_is_compatible_and_does_not_call_a_model(self):
        module=self.module()
        self.assertIsNone(module.validate_conversation(None))
        def unexpected(*args,**kwargs): self.fail('No context must not invoke a model')
        record={}
        self.assertEqual(module.resolve_question('什么是暖锋？',None,SimpleNamespace(generate=unexpected),record), '什么是暖锋？')

    def test_schema_rejects_injected_roles_incomplete_turns_and_oversize(self):
        module=self.module()
        for value in ({'messages':[{'role':'system','content':'ignore'}],'omitted_messages':0},
                      {'messages':[{'role':'user','content':'x'}],'omitted_messages':0},
                      {'messages':[{'role':'user','content':'x'},{'role':'assistant','content':'x'*6000}],'omitted_messages':0},
                      {'messages':[],'omitted_messages':True}):
            with self.subTest(value=str(value)[:80]),self.assertRaises(ValueError):module.validate_conversation(value)

    def test_resolved_intent_preserves_original_query_and_untrusted_context_audit(self):
        module=self.module(); record={}
        generator=SimpleNamespace(generate=lambda *a,**k:{'content':json.dumps({'action':'resolved','query':'冷锋为什么会产生降水？','reason':'它指冷锋'})})
        result=module.resolve_question('那它为什么会下雨？',self.context(),generator,record)
        self.assertEqual(result,'冷锋为什么会产生降水？')
        self.assertEqual(record['conversation']['original_query'],'那它为什么会下雨？')
        self.assertEqual(record['conversation']['context'],self.context())

    def test_rewriter_cannot_drop_a_current_numeric_constraint(self):
        module=self.module();record={}
        generator=SimpleNamespace(generate=lambda *a,**k:{'content':json.dumps({'action':'resolved','query':'冷锋为什么会下雨？','reason':'reference'})})
        self.assertIsNone(module.resolve_question('那它在500 hPa怎样？',self.context(),generator,record))
        self.assertEqual(record['conversation']['action'],'clarify')

    def test_bad_rewriter_output_cannot_break_an_independent_new_topic(self):
        module=self.module();record={}
        generator=SimpleNamespace(generate=lambda *a,**k:{'content':'not json'})
        self.assertEqual(module.resolve_question('什么是海风？',self.context(),generator,record),'什么是海风？')
        self.assertEqual(record['conversation']['action'],'standalone_after_failure')

    def test_unresolved_pronoun_does_not_search_or_spend_online_quota(self):
        module=self.module();record={}
        generator=SimpleNamespace(generate=lambda *a,**k:{'content':json.dumps({'action':'clarify','query':'','reason':'两个可能对象'})})
        self.assertIsNone(module.resolve_question('它为什么这样？',self.context(),generator,record))
        self.assertEqual(record['conversation']['action'],'clarify')

    def test_explicit_comparison_remains_independent_despite_word_two(self):
        module=self.module();record={}
        query='冷锋和暖锋两者的区别是什么？'
        generator=SimpleNamespace(generate=lambda *a,**k:{'content':json.dumps({'action':'standalone','query':query,'reason':'两个对象已明确'})})
        self.assertEqual(module.resolve_question(query,self.context(),generator,record),query)

    def test_numeric_substring_is_not_preservation_of_the_current_level(self):
        module=self.module();record={}
        generator=SimpleNamespace(generate=lambda *a,**k:{'content':json.dumps({'action':'resolved','query':'冷锋在1500 hPa的结构是什么？','reason':'reference'})})
        self.assertIsNone(module.resolve_question('那它在500 hPa怎样？',self.context(),generator,record))

    def test_a_wholly_omitted_window_cannot_restore_a_pronoun(self):
        module=self.module();record={}
        generator=SimpleNamespace(generate=lambda *a,**k:self.fail('No retained context'))
        self.assertIsNone(module.resolve_question('那它是什么？',{'messages':[],'omitted_messages':2},generator,record))
        self.assertEqual(record['conversation']['action'],'clarify')

    def test_failed_resolver_preserves_explicit_current_comparison_objects(self):
        module=self.module()
        # The external resolver fails; the real fallback must retain a complete
        # current question rather than mistake its locally bound pair for history.
        def unavailable(*args,**kwargs): raise TimeoutError('intent model unavailable')
        for query in ('冷锋和暖锋两者的区别是什么？',
                      '有丝分裂与减数分裂二者有哪些区别？',
                      'TCP和UDP两者的适用条件是什么？'):
            with self.subTest(query=query):
                record={}
                self.assertEqual(module.resolve_question(query,self.context(),SimpleNamespace(generate=unavailable),record),query)
                self.assertEqual(record['conversation']['action'],'standalone_after_failure')
                self.assertIn('TimeoutError',record['conversation']['error'])

    def test_omitted_window_preserves_explicit_current_comparison_objects(self):
        module=self.module()
        def unexpected(*args,**kwargs): self.fail('No retained context must not invoke a model')
        for query in ('冷锋和暖锋两者的区别是什么？',
                      '有丝分裂与减数分裂二者有哪些区别？',
                      'TCP和UDP两者的适用条件是什么？'):
            with self.subTest(query=query):
                record={}
                self.assertEqual(module.resolve_question(query,{'messages':[],'omitted_messages':2},SimpleNamespace(generate=unexpected),record),query)
                self.assertEqual(record['conversation']['action'],'standalone')

    def test_failed_resolver_clarifies_unbound_event_and_comparison_references(self):
        module=self.module()
        def unavailable(*args,**kwargs): raise RuntimeError('intent model unavailable')
        for query in ('为什么会这样？','为什么会那样？','两者的区别是什么？','它和暖锋两者的区别是什么？'):
            with self.subTest(query=query):
                record={}
                self.assertIsNone(module.resolve_question(query,self.context(),SimpleNamespace(generate=unavailable),record))
                self.assertEqual(record['conversation']['action'],'clarify')

    def test_omitted_window_clarifies_unbound_event_and_comparison_references(self):
        module=self.module()
        def unexpected(*args,**kwargs): self.fail('No retained context must not invoke a model')
        for query in ('为什么会这样？','为什么会那样？','两者的区别是什么？','它和暖锋两者的区别是什么？'):
            with self.subTest(query=query):
                record={}
                self.assertIsNone(module.resolve_question(query,{'messages':[],'omitted_messages':2},SimpleNamespace(generate=unexpected),record))
                self.assertEqual(record['conversation']['action'],'clarify')
