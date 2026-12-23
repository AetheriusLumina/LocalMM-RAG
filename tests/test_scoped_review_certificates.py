"""Independent supporting clauses, typed arithmetic, partial delivery and retries."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from localmm_rag.source_support import assess_support
from localmm_rag.source_review import reviewable_parts, select_review_input
from localmm_rag.codex_fallback import check_source_events

def gate(question,source,claim):
    return assess_support(question,{'status':'answered','claims':[{'text':claim,'evidence_ids':['E1']}]},[{'id':'E1','text':source}])

class SourceCertificatesTests(unittest.TestCase):
    def test_total_verifies_context_both_operands_and_signs(self):
        q = '码头那一小时，调入和调出加起来变了多少？'
        src = '码头在这一小时内，由调入带来的变动为正 8 人，由调出带来的变动为负 2 人。总变动取两项之和。'
        claim = '在所述码头那一小时内，调入带来的变动为正 8 人，调出带来的变动为负 2 人，两者相加总变动为正 6 人。'
        self.assertFalse(gate(q,src,claim)['review'])
        for invalid in (claim.replace('正 6','正 7'),claim.replace('那一小时','那两小时'),
                        claim.replace('负 2','正 2').replace('正 6','正 10')):
            self.assertTrue(gate(q,src,invalid)['review'])
        self.assertTrue(gate('如果去掉调入，'+q,src,claim)['review'])

    def test_written_count_requires_the_same_unit_and_value(self):
        source = '上层箱子装有三个接头，下层箱子装有六个接头。'
        question = '上层箱子有几个接头？'
        self.assertFalse(gate(question,source,'上层箱子装有三个接头。')['review'])
        self.assertTrue(gate(question,source,'上层箱子装有五个接头。')['review'])
        self.assertTrue(gate(question,source,'上层箱子装有六个接头。')['review'])
        self.assertTrue(gate(question,source,'上层箱子装有三组接头。')['review'])

    def test_restated_subject_requires_the_original_time_action_and_subject(self):
        source = '取样瓶用于盛放水样。采样后密封。'
        question = '采样后，取样瓶怎么处理？'
        self.assertFalse(gate(question,source,'采样后，需要将取样瓶密封。')['review'])
        for text in ('采样前，需要将取样瓶密封。','采样后，需要将取样瓶摇晃。','采样后，需要将试管密封。'):
            self.assertTrue(gate(question,source,text)['review'])

    def test_numeric_sign_change_is_not_a_verbatim_reading(self):
        src = '本段记录的水位变动为负 5 厘米。'
        self.assertTrue(gate('水位变动是多少？',src,src.replace('负','正'))['review'])

    def test_exclusion_cannot_turn_into_retention_during_context_resolution(self):
        from types import SimpleNamespace
        from localmm_rag.conversation import resolve_question
        context = {'messages':[{'role':'user','content':'成本一共是多少？'},
                              {'role':'assistant','content':'请查看清单。'}],'omitted_messages':0}
        original = '那如果只去掉包装这一项，其他不动，总量是多少？'
        for new in ['只保留包装，费用合计多少？','去掉运费，费用合计多少？','去掉包装，费用合计多少？']:
            trace = {'content':json.dumps({'action':'resolved','query':new,'reason':'跟进成本问题'})}
            answer = resolve_question(original,context,SimpleNamespace(generate=lambda *a,**kw: trace),{})
            self.assertEqual(answer,new if new.startswith('去掉包装') else original)

    def test_comparison_uses_both_named_definitions_when_examples_rank_first(self):
        from types import SimpleNamespace
        question = '隔离开关和接地开关最基本的区别是什么？'
        records = ['维修时经常遇到隔离开关和接地开关，两种装置均应定期检查。'] * 7 + [
            '用来隔开电源的装置，称为隔离开关。', '将线路连接至地面的装置，称为接地开关。']
        pool = [dict(id='E'+str(i), chunk_id='test'+str(i), text=text)
                for i,text in enumerate(records,1)]
        packet, _, _ = select_review_input(question, None, pool, SimpleNamespace(chunks={}), {})
        self.assertCountEqual([e['text'] for e in packet['evidence'][:2]], records[-2:])
        self.assertLessEqual(len(packet['evidence']), 6)

    def test_definition_pair_needs_both_names_and_positive_source_sentences(self):
        from localmm_rag.source_review import paired_definition_ranges
        docs = [dict(chunk_id='A',text='在室内持续发声的装置称为鸣笛器。'),
                dict(chunk_id='B',text='本例这种仪器不能称为感应器。')]
        self.assertFalse(paired_definition_ranges('鸣笛器和感应器有什么区别？',docs))
        docs[1]['text'] = '感应器是指能感知状态变化的装置。'
        self.assertFalse(paired_definition_ranges('鸣笛器和灯泡有什么区别，感应器也在厂内。',docs))
        self.assertEqual(set(paired_definition_ranges('鸣笛器和感应器有什么区别？',docs)),{'A','B'})

    def test_conditional_connective_does_not_float_between_alternatives(self):
        q='哪些条件允许放行？';s='温度合格且密封完好时才允许放行。'
        self.assertIn('condition_connective_changed',gate(q,s,'温度合格或密封完好时才允许放行。')['reasons'])
        self.assertNotIn('condition_connective_changed',gate(q,s,s)['reasons'])
    def test_two_supplied_groups_retain_their_own_predicates(self):
        s='短程货柜检查后允许出库。长程货柜安排复审。'
        self.assertIn('subject_role_mismatch',gate('哪类货柜要复审？',s,'长程货柜检查后允许出库。短程货柜安排复审。')['reasons'])
    def test_trial_number_and_different_session_number_must_cooccur(self):
        s='第2轮完成第一次记录，第9轮完成第四次记录。'
        self.assertIn('ordinal_or_event_binding_mismatch',gate('哪一轮完成第四次记录？',s,'第2轮完成第四次记录。')['reasons'])
    def test_bound_sum_requires_correct_sources_and_all_operands(self):
        q='两个部门的票款合计为多少元？';s='外勤部门的结余为正35元，餐饮部门的结余为负8元。合计结余取两个部门之和。'
        good='外勤部门的结余为正35元，餐饮部门的结余为负8元，合计结余为27元。'
        wrong='外勤部门的结余为负8元，餐饮部门的结余为正35元，合计结余为27元。'
        self.assertFalse(gate(q,s,good)['review']);self.assertTrue(gate(q,s,wrong)['review'])
        self.assertTrue(gate(q,s+'还有机动部门结余3元。',good)['review'])
    def test_validated_word_equation_and_unsupported_sibling(self):
        s='第一项为正9元，第二项为负4元。最终账额取两项之和。';wire={'question':'账额合计多少元？','evidence':[{'id':'E1','text':s}]}
        support=[{'evidence_id':'E1','quote':'第一项为正9元，第二项为负4元。'},{'evidence_id':'E1','quote':'最终账额取两项之和。'}]
        good={'text':'正9元加负4元等于5元。','support':support}
        raw={'status':'answered','claims':[good,{'text':'另可退税。','support':[]}]}
        result,audit,omitted=reviewable_parts(raw,wire)
        self.assertEqual(result['status'],'partial');self.assertIn('5元',result['answer']);self.assertNotIn('退税',result['answer'])
        self.assertEqual(len(audit),1);self.assertEqual(omitted,[{'claim_index':1,'reason':'missing_fact_support'}])
        for wrong in ('正9元加负4元等于13元。','正9元加正4元等于13元。'):
            with self.assertRaisesRegex(ValueError,'No review claim'):
                reviewable_parts({'status':'answered','claims':[dict(text=wrong,support=support)]},wire)
    def test_uncited_model_detail_never_escapes_insufficient_status(self):
        result,audit,_=reviewable_parts({'status':'insufficient','claims':[{'text':'缺少编号，但可以确定有17台机器。','support':[]}]},{'evidence':[]})
        self.assertEqual(result['status'],'insufficient');self.assertNotIn('17',result['answer']);self.assertEqual(audit,[])
    def test_route_retry_needs_a_complete_bounded_text_turn(self):
        from localmm_rag.source_transport import record_turn
        import io
        begin={'type':'turn.started'}
        end={'type':'turn.completed','usage':dict(input_tokens=4,output_tokens=1)}
        reply={'type':'item.completed','item':dict(type='agent_message',text='{}')}
        retry=dict(type='error',message='Reconnecting... 2/5 (workspace routing discovery failed)')
        fallback=dict(type='item.completed',item=dict(type='error',message='Falling back from WebSockets to HTTPS transport. workspace routing discovery failed'))
        good=[begin,retry,fallback,reply,end]
        with TemporaryDirectory() as temp:
            path=Path(temp)/'stream'
            def write(items):
                path.write_text('\n'.join(json.dumps(e) for e in items),encoding='utf8')
            write(good)
            self.assertEqual(check_source_events(path),dict(reconnect=1,https_fallback=1))
            turn=dict(starts=0,completions=0,reconnect=0,https_fallback=0,usage={},
                      answer_digest=None,failed=False,end_of_stream=False)
            record_turn(io.BytesIO(path.read_bytes()),io.BytesIO(),turn)
            self.assertFalse(turn['failed'])
            self.assertTrue(turn['end_of_stream'] and turn['answer_digest'])
            for bad in ([begin,retry,end],[begin,retry,reply],[begin,reply,retry,end],
                        [begin,retry,dict(type='turn.failed'),reply,end],
                        [begin,dict(retry,message=retry['message']+' unknown'),reply,end],
                        [begin,dict(retry,code='invalid'),reply,end],
                        [begin,retry,fallback,fallback,reply,end],[begin]+[retry]*6+[reply,end],
                        [begin,retry,dict(type='item.completed',item=dict(type='command_execution')),reply,end]):
                write(bad)
                with self.assertRaises(ValueError):check_source_events(path)

    def test_connection_warning_requires_one_live_turn_and_terminal_completion(self):
        message={'type':'error','message':'Reconnecting... 2/5 (stream disconnected before completion: tls handshake eof)'}
        begin={'type':'turn.started'};end={'type':'turn.completed'}
        reply={'type':'item.completed','item':{'type':'agent_message','text':'answer'}}
        with TemporaryDirectory() as temp:
            log=Path(temp)/'events.jsonl'
            for ev,ok in (([begin,message,reply,end],True),([begin,message],False),([message,begin,reply,end],False),
                ([begin,reply,message,end],False),([begin,{'type':'error','message':'other'},end],False)):
                log.write_text('\n'.join(json.dumps(x) for x in ev),encoding='utf8')
                if ok:self.assertEqual(check_source_events(log)['reconnect'],1)
                else:
                    with self.assertRaises(ValueError):check_source_events(log)

