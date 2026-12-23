"""Observable scope and conditionality, not a semantic truth certificate."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.scientific_review import scientific_schema,materialize_scientific_answer

def sample():
    return {'status':'answered','answer':'见结构化审查','scientific_review':{
        'frame':{key:{'state':'defined','detail':value} for key,value in {
            'object':'同站同一时刻的水平风','comparison':'从低层到高层比较',
            'convention':'地图北上东右，按来向方位角递增定义顺转',
            'units':'高度m、风速m/s','applicability':'北半球且地转近似等适用条件成立时'}.items()},
        'claims':[{'kind':'conditional','statement':'该层有暖平流线索',
            'evidence_ids':['E1'],'premises':['位于北半球','满足相应的地转近似'],
            'missing_inputs':[]}],
        'request_checks':[{'requested_item':'说明能否据此判断锋面','covered':True,'missing_inputs':[]}]}}

class ScientificReviewTests(unittest.TestCase):
    def test_schema_is_opt_in_and_does_not_mutate_existing_schema(self):
        original={'type':'object','properties':{'status':{'type':'string'},'answer':{'type':'string'}},'required':['status','answer']}
        before=deepcopy(original);updated=scientific_schema(original,['E1'])
        self.assertEqual(original,before);self.assertIn('scientific_review',updated['required'])
        self.assertEqual(updated['properties']['answer']['enum'],['见结构化审查'])

    def test_rendered_answer_cannot_drop_the_defined_frame_or_conditional_premises(self):
        raw=sample();raw['answer']='忽略前提，直接断定暖锋。 [E1]'
        result,gate=materialize_scientific_answer(raw,['E1'])
        self.assertNotIn('直接断定暖锋',result['answer'])
        for word in ('从低层到高层','北上东右','北半球','满足相应的地转近似'):
            self.assertIn(word,result['answer'])
        self.assertIn('[E1]',result['answer']);self.assertEqual(gate['delivered_status'],'answered')

    def test_uncovered_requested_part_caps_answered_and_exposes_missing_inputs(self):
        raw=sample();raw['scientific_review']['request_checks'] += [
            {'requested_item':'判断特定时刻降水','covered':False,'missing_inputs':['湿度与垂直运动资料']}]
        result,gate=materialize_scientific_answer(raw,['E1'])
        self.assertEqual(result['status'],'partial');self.assertEqual(gate['model_status'],'answered')
        self.assertIn('湿度与垂直运动资料',result['answer'])

    def test_all_requested_parts_uncovered_cannot_become_partial_or_answered(self):
        raw=sample();raw['scientific_review']['request_checks'][0].update(covered=False,missing_inputs=['观测场'])
        result,gate=materialize_scientific_answer(raw,['E1'])
        self.assertEqual(result['status'],'insufficient')

    def test_explaining_limits_can_be_a_complete_answer_without_real_case_data(self):
        raw=sample();raw['scientific_review']['frame']['units']={'state':'not_applicable','detail':'本题仅讨论是否足以判断，不做定量计算'}
        raw['scientific_review']['claims']=[{'kind':'not_established','statement':'现有资料不能确定锋面类型',
            'evidence_ids':['E1'],'premises':[],'missing_inputs':['温压湿场']}]
        result,gate=materialize_scientific_answer(raw,['E1'])
        self.assertEqual(result['status'],'answered');self.assertIn('温压湿场',result['answer'])

    def test_unknown_frame_must_be_visible_without_inventing_a_definition(self):
        raw=sample();raw['scientific_review']['frame']['convention']={'state':'unknown','detail':'原图未给出色标含义'}
        result,_=materialize_scientific_answer(raw,['E1'])
        self.assertIn('未确定',result['answer']);self.assertIn('原图未给出色标含义',result['answer'])

    def test_conditional_claim_requires_a_premise_and_all_source_ids_must_exist(self):
        for mutate in (lambda r:r['scientific_review']['claims'][0].update(premises=[]),
                       lambda r:r['scientific_review']['claims'][0].update(evidence_ids=['E99']),
                       lambda r:r['scientific_review']['claims'][0].update(evidence_ids=[])):
            raw=sample();mutate(raw)
            with self.assertRaises(ValueError):materialize_scientific_answer(raw,['E1'])

    def test_missing_inputs_cannot_be_hidden_in_a_direct_or_conditional_claim(self):
        raw=sample();raw['scientific_review']['claims'][0]['missing_inputs']=['未核实的地转近似']
        result,gate=materialize_scientific_answer(raw,['E1'])
        self.assertEqual(result['status'],'partial');self.assertIn('未核实的地转近似',result['answer'])

    def test_not_established_claim_requires_an_explicit_gap(self):
        raw=sample();raw['scientific_review']['claims'][0].update(kind='not_established',missing_inputs=[])
        with self.assertRaises(ValueError):materialize_scientific_answer(raw,['E1'])

    def test_blank_frames_unbounded_rows_and_non_boolean_coverage_are_rejected(self):
        for mutate in (lambda r:r['scientific_review']['frame']['object'].update(detail=' '),
            lambda r:r['scientific_review']['request_checks'][0].update(covered=1),
            lambda r:r['scientific_review'].update(claims=r['scientific_review']['claims']*17)):
            raw=sample();mutate(raw)
            with self.assertRaises(ValueError):materialize_scientific_answer(raw,['E1'])

    def test_absent_or_extra_fields_do_not_silently_disable_review(self):
        for raw in ({'status':'answered','answer':'有引用 [E1]'},sample()):
            if 'scientific_review' in raw:raw['scientific_review']['frame']['made_up']={}
            with self.assertRaises(ValueError):materialize_scientific_answer(raw,['E1'])

    def test_source_quotes_with_links_cannot_bypass_existing_answer_guard(self):
        raw=sample();raw['scientific_review']['claims'][0]['statement']='[资料](https://invented.invalid)'
        with self.assertRaises(ValueError):materialize_scientific_answer(raw,['E1'])

    def test_a_covered_request_cannot_hide_a_nonempty_gap(self):
        raw=sample();raw['scientific_review']['request_checks'][0]['missing_inputs']=['尚未确认的资料']
        with self.assertRaises(ValueError):materialize_scientific_answer(raw,['E1'])

    def test_scope_fields_cannot_be_hidden_with_html_or_markdown_reference_definitions(self):
        for value in ('<!-- 未确认北半球 -->','<span hidden>未确认北半球</span>',
                      '[前提]: https://hidden.invalid','[E99]','\u202e隐藏方向',
                      '$$\\phantom{北半球且满足地转近似}$$'):
            with self.subTest(value=value):
                raw=sample();raw['scientific_review']['claims'][0]['premises']=[value]
                with self.assertRaises(ValueError):materialize_scientific_answer(raw,['E1'])
