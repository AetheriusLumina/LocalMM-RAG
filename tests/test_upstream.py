"""Codex must review candidate evidence and an optional unverified draft."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.upstream import codex_review_schema,validate_upstream_review,local_draft_input


def review(coverage='complete',draft='not_provided'):
    return {'coverage':coverage,'evidence_checks':[
        {'evidence_id':'E1','usefulness':'direct','reason':'直接回答问题'},
        {'evidence_id':'E2','usefulness':'irrelevant','reason':'未支持当前目标'}],
        'draft_check':{'decision':draft,'useful_parts':[],'issues':['未提供本地草稿'] if draft=='not_provided' else []}}


class UpstreamReviewTests(unittest.TestCase):
    def test_schema_adds_review_without_mutating_local_schema(self):
        schema={'type':'object','properties':{'status':{'type':'string'},'answer':{'type':'string'}},'required':['status','answer'],'additionalProperties':False}
        original=copy.deepcopy(schema);updated=codex_review_schema(schema,['E1','E2'])
        self.assertEqual(schema,original);self.assertIn('upstream_review',updated['required'])
        self.assertEqual(updated['properties']['upstream_review']['properties']['evidence_checks']['items']['properties']['evidence_id']['enum'],['E1','E2'])

    def test_missing_duplicate_or_unknown_evidence_review_is_rejected(self):
        for checks in [review()['evidence_checks'][:1],review()['evidence_checks']+[review()['evidence_checks'][0]],
                       [review()['evidence_checks'][0],{'evidence_id':'E99','usefulness':'direct','reason':'错误来源'}]]:
            with self.assertRaises(ValueError):
                validate_upstream_review(review()|{'evidence_checks':checks},['E1','E2'],['E1'],'answered',False)

    def test_irrelevant_sources_cannot_be_cited_or_complete_without_direct_support(self):
        with self.assertRaises(ValueError):validate_upstream_review(review(),['E1','E2'],['E2'],'answered',False)
        candidate=review();candidate['evidence_checks'][0]['usefulness']='context'
        with self.assertRaises(ValueError):validate_upstream_review(candidate,['E1','E2'],['E1'],'answered',False)

    def test_answer_status_must_match_reviewed_request_coverage(self):
        candidate=review('none');candidate['evidence_checks'][0]['usefulness']='context'
        validate_upstream_review(candidate,['E1','E2'],[],'insufficient',False)
        with self.assertRaises(ValueError):validate_upstream_review(candidate,['E1','E2'],[],'answered',False)

    def test_factual_answer_must_cite_at_least_one_reviewed_direct_source(self):
        candidate=review();candidate['evidence_checks'][1]['usefulness']='context'
        for status,coverage in [('answered','complete'),('partial','partial')]:
            candidate['coverage']=coverage
            with self.assertRaises(ValueError):
                validate_upstream_review(candidate,['E1','E2'],['E2'],status,False)
            validate_upstream_review(candidate,['E1','E2'],['E1','E2'],status,False)

    def test_failed_retry_does_not_hide_an_earlier_nonempty_draft(self):
        errors=['unknown citation','InferenceError on retry']
        candidate=local_draft_input(None,[{'content':'invalid JSON [E99]'},{'content':''}],errors)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate['raw_last_output'],'invalid JSON [E99]')
        self.assertEqual(candidate['validation_errors'],errors)

    def test_draft_absence_and_rejection_cannot_be_reported_as_adoption(self):
        with self.assertRaises(ValueError):validate_upstream_review(review(draft='useful'),['E1','E2'],['E1'],'answered',False)
        candidate=review(draft='not_useful');candidate['draft_check']['useful_parts']=['未经支持的内容']
        with self.assertRaises(ValueError):validate_upstream_review(candidate,['E1','E2'],['E1'],'answered',True)
        with self.assertRaises(ValueError):validate_upstream_review(review(),['E1','E2'],['E1'],'answered',True)

    def test_valid_partial_adoption_preserves_review_and_explicit_issues(self):
        candidate=review(draft='partly_useful');candidate['draft_check']['useful_parts']=['可核对的分类名称']
        candidate['draft_check']['issues']=['删去没有来源的机制解释']
        self.assertEqual(validate_upstream_review(candidate,['E1','E2'],['E1'],'answered',True),candidate)

    def test_valid_and_invalid_local_drafts_remain_separate_from_source_truth(self):
        self.assertIsNone(local_draft_input(None,[],[]))
        self.assertIsNone(local_draft_input(None,[],['network failure before any output']))
        draft={'status':'insufficient','answer':'缺少证据','evidence_ids':[]}
        self.assertEqual(local_draft_input(draft,[{'content':'raw'}],[])['validated_answer'],draft)
        invalid=local_draft_input(None,[{'content':'invalid JSON [E99]'}],['unknown citation'])
        self.assertEqual(invalid['raw_last_output'],'invalid JSON [E99]')
        self.assertEqual(invalid['validation_errors'],['unknown citation'])
