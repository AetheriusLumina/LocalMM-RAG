"""Old questions yield fresh registered IDs; old answers never become evidence."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'src')]
import test_note_search as fixtures
from localmm_rag.note_candidates import collect_note_candidates


class NoteCandidateTests(unittest.TestCase):
    def setUp(self):fixtures.NoteSearchTests.setUp(self);self.index_note()
    def index_note(self):self.search.index_note(self.note['note_id'],self.owner,self.profile,[1.,0.,0.])
    def collect(self,**kwargs):
        policy={'threshold':.65,'limit':3,'max_candidates':64,'budget_seconds':1,'exclude_trace_id':'current'};policy.update(kwargs)
        return collect_note_candidates(self.search,self.owner,self.profile,[1.,0.,0.],self.index,**policy)

    def test_only_current_chunk_ids_are_candidates_no_old_answer_or_question_text(self):
        result=self.collect();self.assertEqual(result['status'],'complete');self.assertEqual(result['candidate_ids'],['b::c'])
        self.assertEqual(result['audit']['eligible_candidate_ids'],['b::c'])
        for text in ('UNVERIFIED OLD ANSWER','warm advection',self.owner):self.assertNotIn(text,json.dumps(result))
        self.index.embed.assert_not_called()

    def test_other_owner_or_excluded_book_has_no_candidates(self):
        result=collect_note_candidates(self.search,self.other,self.profile,[1.,0.,0.],self.index,
            threshold=.65,limit=3,max_candidates=64,budget_seconds=1)
        self.assertEqual(result['candidate_ids'],[])
        self.index.chunks={};self.assertEqual(self.collect()['candidate_ids'],[])

    def test_changed_current_source_cannot_be_reused(self):
        self.chunk['semantic_text']='new content'
        self.assertEqual(self.collect()['candidate_ids'],[])

    def test_inactive_question_family_not_used(self):
        self.search.reviews.change(self.note['note_id'],self.owner,action='flag',comment='Check sign',expected_revision=0,request_id='e'*32)
        self.assertEqual(self.collect()['candidate_ids'],[])

    def second(self,question='other wording',chunk=None):
        result={**self.result,'trace_id':'second_trace'}
        if chunk:
            self.index.chunks[chunk['chunk_id']]=chunk
            result['answer']='different [E2]';result['sources']=[{'id':'E2','chunk_id':chunk['chunk_id'],'book_id':'b','version':'v1','source_sha256':'b'*64,'pdf_pages':[3,3]}]
        note=self.store.capture(self.owner,self.conversation,question,result,self.index)
        self.search.index_note(note['note_id'],self.owner,self.profile,[1.,0.,0.]);return note

    def test_deduplicates_same_registered_source_from_distinct_old_questions(self):
        self.second();result=self.collect()
        self.assertEqual(result['candidate_ids'],['b::c']);self.assertEqual(len(result['audit']['notes']),2)

    def test_candidate_limit_does_not_silently_trim_or_discard_private_ids(self):
        self.second(chunk={**self.chunk,'chunk_id':'b::d','original_chunk_id':'d','pdf_page_start':3,'pdf_page_end':3})
        result=self.collect(max_candidates=1)
        self.assertEqual(result['status'],'candidate_limit_exceeded');self.assertEqual(result['candidate_ids'],[])
        self.assertEqual(set(result['audit']['eligible_candidate_ids']),{'b::c','b::d'})

    def test_exhausted_overall_budget_keeps_lookup_audit_but_no_candidate_claim(self):
        with patch('localmm_rag.note_candidates.time.perf_counter',side_effect=[0.,0.,2.,2.,2.]):result=self.collect()
        self.assertEqual(result['status'],'budget_exhausted');self.assertEqual(result['candidate_ids'],[])
        self.assertEqual(len(result['audit']['navigation']['scores']),1)

    def test_final_elapsed_observation_cannot_report_complete_after_deadline(self):
        with patch('localmm_rag.note_candidates.time.perf_counter',side_effect=[0.,0.,0.,0.,.99,1.01]):result=self.collect()
        self.assertEqual(result['status'],'budget_exhausted');self.assertEqual(result['candidate_ids'],[])
        self.assertEqual(result['audit']['eligible_candidate_ids'],['b::c'])

    def test_withdrawal_after_navigation_check_is_rechecked_before_use(self):
        original=self.store.originals;calls=[]
        def changed(*args):
            result=original(*args)
            if not calls:self.search.reviews.change(self.note['note_id'],self.owner,action='withdraw',comment='withdraw',expected_revision=0,request_id='e'*32)
            calls.append(1);return result
        with patch.object(self.store,'originals',side_effect=changed):result=self.collect()
        self.assertEqual(result['candidate_ids'],[])

    def test_source_removed_after_lookup_is_rechecked_before_use(self):
        original=self.store.originals;calls=[]
        def changed(*args):
            result=original(*args)
            if not calls:self.index.chunks.clear()
            calls.append(1);return result
        with patch.object(self.store,'originals',side_effect=changed):result=self.collect()
        self.assertEqual(result['candidate_ids'],[])

    def test_optional_lookup_io_failure_returns_unavailable_for_normal_retrieval(self):
        with patch.object(self.search,'related',side_effect=OSError('fixture disk error')):result=self.collect()
        self.assertEqual(result['status'],'unavailable');self.assertEqual(result['candidate_ids'],[])

    def test_invalid_policy_or_incompatible_current_embedding_space_is_rejected(self):
        for values in ({'limit':True},{'threshold':float('nan')},{'max_candidates':0},{'budget_seconds':6}):
            with self.assertRaises(ValueError):self.collect(**values)
        self.index.manifest={**self.profile,'model_digest':'f'*64}
        with self.assertRaises(ValueError):self.collect()


if __name__=='__main__':unittest.main()
