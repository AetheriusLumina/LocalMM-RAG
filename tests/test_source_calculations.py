"""Offline arithmetic uses only the cited rule, observations and current question."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from localmm_rag.source_calculations import calculate_from_sources, calibration_mismatch
from localmm_rag.source_review import reviewable_parts


class LinearScaleTests(unittest.TestCase):
    sample=[dict(id='E2',text='刻度变化均匀时，可采用线性插值法定位。')]
    first='直尺两端读数分别为12和24厘米，标出15厘米的位置，怎么做？'
    def run_case(self,question,prior=(),sources=None):
        from localmm_rag.source_calculations import scale_lesson
        return scale_lesson(question,list(prior),self.sample if sources is None else sources)
    def test_diagnostic_hint_uses_only_active_measurements(self):
        turn='我从12往右量了三分之一，哪一步反了？先让我自己改。'
        result=self.run_case(turn,[self.first])
        self.assertEqual(result['mode'],'hint')
        self.assertNotIn('1/4',result['answer'])
        self.assertIsNone(self.run_case(turn.replace('12','19'),[self.first]))
        self.assertIsNone(self.run_case(turn,[self.first,'起点改成相反方向。']))
        from localmm_rag.source_support import uncovered_subquestions
        self.assertEqual(uncovered_subquestions('刻度怎么看？先让我自己改。','先看刻度。'),[])
        self.assertTrue(uncovered_subquestions('刻度怎么看？误差范围呢？','先看刻度。'))

    def test_fraction_keeps_the_origin_and_endpoint_order(self):
        for a,b,x,y in [('12','24','15','1/4'),('24','12','15','3/4'),('-3','6','0','1/3'),
                        ('12.5','15.5','13.5','1/3')]:
            result=self.run_case(f'刻度两端为{a}和{b}厘米，目标是{x}厘米，如何定位？')
            self.assertIn(y,result['answer'])
            self.assertIn(a,result['answer'].replace('−','-'))
            self.assertEqual(result['source_id'],'E2')

    def test_clue_then_change_then_check_without_disclosing_result(self):
        first=self.run_case(self.first+'先只给提示。')
        self.assertNotIn('1/4',first['answer'])
        self.assertEqual(first['mode'],'hint')
        revised='读数改为12和28，目标是22，先只给提示。'
        after=self.run_case('两端间距八厘米，怎么验算？',[self.first,revised])
        self.assertIn('5/8',after['answer'])
        self.assertIn('5厘米',after['answer'])
        variant=self.run_case('出一道交换左右端点的练习，别写解法。',[self.first,revised])
        self.assertEqual(variant['mode'],'exercise')
        self.assertNotIn('5/8',variant['answer'])
        self.assertLess(variant['answer'].index('28'),variant['answer'].index('12'))

    def test_missing_rule_and_unsafe_inferences_fail_closed(self):
        for original in ['两端分别为8和8，目标为8。','两端为1和5，目标是8。','两端为2秒和6米，目标为4米。',
                         '我买了2件和6件，花费4元。','两端为8和20，目标为12或16。','两端为2和8，目标为4，但刻度非线性。']:
            self.assertIsNone(self.run_case(original))
        for text in ('只记录刻度。','禁止采用线性插值法。','并不均匀，不可内插。'):
            self.assertIsNone(self.run_case(self.first,sources=[dict(id='E1',text=text)]))
        self.assertIsNone(self.run_case('两端间距八厘米，怎么验算？',[self.first,'换个问题，谈谈生物。']))
        self.assertIsNone(self.run_case('用图上的标记读出实际长度。',[self.first]))

RULE = '装载率等于实测货物质量除以额定容量，再乘以百分之百。装载率变化本身不能单独证明货物质量增减。'
DATA = '货舱将货物质量设为恒定的 9 千克。扩容前额定容量为 12 千克，扩容后为 36 千克。'
ASK = '扩容前后，装载率分别是多少，相差几个百分点？'
OFFSET = ('入口秤在已知质量 5.0 千克的参考台上显示 4.5 千克。'
          '假定秤偏差为常数，校正后的质量等于示值减去“示值减参考值”的偏差。')
READING = '入口秤显示 20.0 千克，沿用常数偏差，该报多少？'


def calc(question, data, rule=RULE, ids=('E2', 'E1')):
    return calculate_from_sources(question, ids, [{'id':'E1', 'text':data}, {'id':'E2', 'text':rule}])


class SourceCalculationTests(unittest.TestCase):
    def test_ratio_rederived_without_a_model_or_a_reference_answer(self):
        detail = calc(ASK, DATA)
        self.assertEqual(set(detail['evidence_ids']), {'E1', 'E2'})
        for piece in ('9 ÷ 12', '75%', '9 ÷ 36', '25%', '下降 50 个百分点', '[E1]', '[E2]'):
            self.assertIn(piece, detail['answer'])

    def test_ratio_handles_increase_and_unchanged(self):
        self.assertIn('上升 15 个百分点', calc(ASK, DATA.replace('36 ', '10 '))['answer'])
        self.assertIn('相差 0 个百分点', calc(ASK, DATA.replace('36 ', '12 '))['answer'])

    def test_missing_or_conflicting_information_keeps_the_pending_path(self):
        for changed in [DATA.replace('36 千克','0 千克'), DATA.replace('12 千克','12 克'),
                        DATA.replace('恒定','变化'), DATA.replace('扩容后','清点后'),
                        DATA + DATA, DATA.replace('9 千克','9 千克左右'),
                        DATA.replace('额定容量','实际容量'), DATA.replace('扩容前','假如扩容前'), DATA.replace('将','若将')]:
            with self.subTest(text=changed):
                self.assertIsNone(calc(ASK, changed))
        self.assertIsNone(calc(ASK, DATA, ids=['E1']))
        self.assertIsNone(calc(ASK, DATA, RULE.replace('除以','乘以')))
        self.assertIsNone(calc(ASK, DATA, RULE + RULE))
        self.assertIsNone(calc(ASK.replace('装载率','合格率'), DATA))
        self.assertIsNone(calc('如果增加 1 千克，'+ASK, DATA))

    def test_conclusion_needs_an_explicit_limit_in_the_cited_rule(self):
        q = '装载率降低能证明货物质量减少吗？能用数字举个反例吗？'
        result = calc(q, DATA)
        self.assertIn('不能单独证明货物质量增减', result['answer'])
        self.assertIsNone(calc(q, DATA, RULE.split('。')[0]+'。'))
        self.assertIsNone(calc(q, DATA.replace('36 千克','10 千克')))

    def test_negative_constant_offset_and_wrong_scale(self):
        text = calc(READING, OFFSET, ids=['E1'])['answer']
        for term in ('4.5 − 5.0', '20.0 − (−0.5)', '20.5 千克', '[E1]'):
            self.assertIn(term, text)
        for question in (READING.replace('入口','出口'), READING.replace('千克','克'),
                         READING.replace('常数','变化'), READING.replace('入口秤','入口流量计'),
                         READING+'另一台显示 25 千克呢？'):
            self.assertIsNone(calc(question, OFFSET, ids=['E1']))
        for data in (OFFSET.replace('常数','变量'), OFFSET.replace('减参考值','加参考值'),
                     OFFSET.replace('4.5 千克','4.5 克'), OFFSET + OFFSET):
            self.assertIsNone(calc(READING, data, ids=['E1']))

    def test_same_source_needs_only_one_citation_per_equation(self):
        result = calc(ASK, DATA+'。'+RULE, ids=['E1'])
        self.assertNotIn('[E1][E1]', result['answer'])

    def test_never_transfer_a_calibration_to_another_scale(self):
        wrong = READING.replace('入口', '出口')
        inputs = [{'id':'E1','text':OFFSET}]
        result = calibration_mismatch(wrong, inputs)
        self.assertIn('出口秤', result['answer'])
        self.assertIn('入口秤', result['answer'])
        self.assertNotIn('20.5', result['answer'])
        self.assertIsNone(calibration_mismatch(READING, inputs))
        self.assertIsNone(calibration_mismatch(wrong, inputs + [
            {'id':'E2','text':OFFSET.replace('入口','出口')}]))
        self.assertIsNone(calibration_mismatch('入口秤放在哪里？', inputs))

    def test_scoped_review_cannot_transfer_a_numeric_result_to_another_scale(self):
        payload = {'question':READING.replace('入口','出口'),
                   'evidence':[{'id':'E1','text':OFFSET}]}
        raw = {'status':'answered','claims':[{
            'text':'出口秤的示值为 20.0 千克，沿用入口秤的常数偏差，校正后为 20.5 千克。',
            'support':[{'evidence_id':'E1','quote':OFFSET}]}]}
        with self.assertRaises(ValueError):
            reviewable_parts(raw,payload)

    def test_unreferenced_or_incomplete_inputs_are_never_used(self):
        self.assertIsNone(calc(ASK, DATA, ids=['E2']))
        self.assertIsNone(calc(ASK, DATA, ids=['E2','E9']))
        self.assertIsNone(calc(READING, OFFSET, ids=[]))


class ListedIntervalTests(unittest.TestCase):
    source='设备轮检周期，首班（每日01、09、17时）统计前4小时记录，次班（每日03、15时）统计前2小时记录。停机期间不计。'
    def apply(self,q,source=None,prior='',rev=False,other=None):
        from localmm_rag.source_calculations import interval_from_source
        data=source or self.source
        return interval_from_source(q,prior,dict(chunk_id='p',text=data),
            [dict(id='E4',chunk_id='p',text=other or data)],revised=rev)

    def test_alternate_listed_time_is_a_new_exercise_without_the_result(self):
        from localmm_rag.source_calculations import interval_practice
        material=dict(chunk_id='p',text=self.source)
        q='换个整点让我自己推，先别给结果。'
        old='设备轮检周期上午九点往前推到几点？'
        def apply(msg=q,history=None,body=None):
            return interval_practice(msg,history if history is not None else [old],material,
                                     [dict(id='E4',chunk_id='p',text=body or self.source)])
        raw=apply()
        self.assertNotIn('09:00',raw['task'])
        self.assertIn('设备轮检周期',raw['task'])
        self.assertEqual(raw['task'].count(':00'),1)
        self.assertNotIn('小时',raw['task'])
        self.assertIsNone(apply(body='不同版本'))
        self.assertIsNone(apply('换个单位让我自己做，别给答案。'))
        self.assertIsNone(apply(history=[]))
        self.assertIsNone(apply(history=[old,'设备轮检周期下午三点往前算多久？']))
        self.assertIsNone(apply(history=[old,'换个话题说植物。']))
        self.assertIsNone(apply(history=['我不记得时候了。']))

    def test_named_range_across_two_days(self):
        a=self.apply('设备轮检周期凌晨一点往前算到什么时候？')
        self.assertIn('前一日 21:00 至 01:00',a['answer'])
        self.assertIn('停机期间不计',a['answer'])
        self.assertEqual((a['status'],a['evidence_ids']),('partial',['E4']))

    def test_changed_hour_inherits_topic_only_with_a_verified_correction(self):
        q='我说错了，改成下午三点，还往前数那么久吗？'
        before='设备轮检周期上午九点这次多久？'
        self.assertIsNone(self.apply(q,prior=before))
        a=self.apply(q,prior=before,rev=True)
        self.assertEqual(a['duration_hours'],2)
        self.assertIn('05:00 至 09:00',a['answer'])
        self.assertIn('13:00 至 15:00',a['answer'])

    def test_ambiguous_or_off_task(self):
        for q in ('下午三点半往回推多久','上午十点往回推多久','九点往回推多久',
                  '上午九点和下午三点的时段','下午三点往回多久，只提示','下午三点往前有没有实际记录',
                  '15:30往前多久','早上9点15分往前数多久','上午九点为什么往回算'):
            with self.subTest(q=q):self.assertIsNone(self.apply('设备轮检周期'+q))
        self.assertIsNone(self.apply('工厂供电区间上午九点往回算多久'))

    def test_decline_conflicts_approximations_and_missing_sources(self):
        q='设备轮检周期上午九点往回推多久'
        for change in ('09、15','03、09'):
            self.assertIsNone(self.apply(q,self.source.replace('03、15',change)))
        for change in ('前约4小时','前4小时以上','前4小时半','前4小时或前2小时','前4个半小时'):
            self.assertIsNone(self.apply(q,self.source.replace('前4小时',change)))
        self.assertIsNone(self.apply(q,other='未找到指定段落'))
        self.assertIsNone(self.apply(q,self.source+'[link](url)'))


class DirectedStepTests(unittest.TestCase):
    def apply(self, given='入口在左出口在右', claim='我画的是管路流向，从右边指向左边。帮我看这一步。',
              rule='管路流向由入口指向出口。', extra=()):
        from localmm_rag.source_calculations import check_directed_step
        return check_directed_step(given,claim,[dict(id='E2',text=rule),*extra])

    def test_check_labels_and_student_order_in_both_directions(self):
        correction=self.apply()
        self.assertIn('从左指向右',correction['answer'])
        self.assertFalse(correction['matches'])
        self.assertEqual(correction['evidence_ids'],['E2'])
        self.assertEqual(correction['status'],'partial')
        self.assertTrue(self.apply('出口在左，入口在右')['matches'])
        self.assertTrue(self.apply('入口在右，出口在左')['matches'])
        self.assertTrue(self.apply('储罐在上，水池在下','我画的水流是从上到下，帮我核对。','水流从储罐流向水池。')['matches'])

    def test_missing_or_conflicting_bindings_do_not_certify_an_arrow(self):
        for rule in ('管路流向不能由入口指向出口。','管路流向一般由入口指向出口。','其他方向从入口到出口。',
                     '假设管路流向由入口指向出口。','管路流向由入口指向出口时必须关阀。'):
            self.assertIsNone(self.apply(rule=rule),rule)
        for given in ('入口在左','入口在右出口在右','入口在左出口在下','入口可能在左，出口在右'):
            self.assertIsNone(self.apply(given),given)
        self.assertIsNone(self.apply(extra=[dict(id='E3',text='管路流向从出口到入口。')]))
        self.assertIsNone(self.apply(claim='我画的是管路流向，从右到左还是从左到右？'))
        self.assertIsNone(self.apply(claim='我画的是管路流向，从右到左，再画什么？请继续。'))


class LabelBindingTests(unittest.TestCase):
    def compare(self,claim,refs,other='内部检修窗口'):
        from localmm_rag.source_calculations import check_definition_values
        data=[dict(id='E2',chunk_id='x',text='XX——内部检修窗口，限5小时。'),
              dict(id='E5',chunk_id='y',text='YY——设备运行窗口，限8小时。')]
        raw=dict(status='answered',claims=[dict(text=claim,evidence_ids=refs),
                                          dict(text='请分别核查。',evidence_ids=['E2','E5'])])
        return check_definition_values(other,raw,data,['x','y'])

    def test_conflicting_value_preserves_both_sources(self):
        r=self.compare('YY 限5小时。',['E5'])
        self.assertEqual(r['evidence_ids'],['E2','E5'])
        self.assertEqual(r['status'],'partial')
        self.assertIn('YY——设备运行窗口，限8小时。',r['answer'])
        self.assertNotIn('YY 限5小时。',r['answer'])

    def test_ambiguous_source_or_unknown_label_does_not_replace_an_answer(self):
        self.assertIsNone(self.compare('YY 限8小时。',['E5']))
        self.assertIsNone(self.compare('ZZ 限5小时。',['E5']))
        self.assertIsNone(self.compare('YY 记录了5次。',['E5']))
        self.assertIsNone(self.compare('YY 与 XX 都限5小时。',['E2','E5']))
        self.assertIsNone(self.compare('YY 限5小时。',['E5'],'另一项'))
