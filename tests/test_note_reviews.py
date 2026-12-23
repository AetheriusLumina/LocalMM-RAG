"""Unverified corrections withdraw recommendations without erasing original drafts."""
import json
from pathlib import Path
import sys
import unittest

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'src')]
import test_note_search as fixtures
from localmm_rag.note_reviews import NoteReviews,ReviewConflict


class NoteReviewTests(unittest.TestCase):
    def setUp(self):
        fixtures.NoteSearchTests.setUp(self)
        self.reviews=NoteReviews(self.store)
        self.identifier=self.note['note_id']

    def change(self,**overrides):
        values={'action':'flag','comment':'The sign needs checking.','expected_revision':0,'request_id':'e'*32}
        values.update(overrides)
        return self.reviews.change(self.identifier,self.owner,**values)

    def canonical(self):
        with self.store._connect() as db:return db.execute('SELECT * FROM notes ORDER BY note_id').fetchall()

    def test_owner_can_reinstate_only_a_paused_family_with_a_current_revision(self):
        before=self.canonical()
        with self.assertRaises(ReviewConflict):
            self.change(action='restore')
        self.change(action='withdraw')
        with self.assertRaises(ReviewConflict):
            self.change(action='restore',request_id='1'*32)
        action=dict(action='restore',comment='Reviewed original',expected_revision=1,request_id='2'*32)
        restored=self.change(**action)
        self.assertEqual(self.change(**action),restored)
        self.assertEqual(restored['review']['status'],'active')
        self.assertEqual([e['action'] for e in restored['review']['events']],['withdraw','restore'])
        self.assertNotIn('已撤回推荐',restored['markdown'])
        self.assertEqual(self.canonical(),before)

    def test_flag_is_append_only_and_live_markdown_warns_before_original_draft(self):
        before=self.canonical();old=self.store.get(self.identifier,self.owner)['markdown']
        updated=self.change()
        self.assertEqual(updated['review']['status'],'flagged')
        self.assertEqual(updated['review']['revision'],1)
        self.assertEqual(self.canonical(),before)
        self.assertEqual(self.store.get(self.identifier,self.owner)['markdown'],old)
        self.assertLess(updated['markdown'].index('用户纠错'),updated['markdown'].index('UNVERIFIED OLD ANSWER'))
        self.assertIn('未经独立核验',updated['markdown'])

    def test_withdraw_and_all_review_comments_remain_unverified(self):
        self.change()
        result=self.change(action='withdraw',comment='Do not recommend this.',expected_revision=1,request_id='f'*32)
        self.assertEqual(result['state'],'draft')
        self.assertEqual(result['review']['status'],'withdrawn')
        self.assertEqual(len(result['review']['events']),2)

    def test_wrong_owner_cannot_read_or_write(self):
        with self.assertRaises(KeyError):self.reviews.view(self.identifier,self.other)
        with self.assertRaises(KeyError):self.reviews.change(self.identifier,self.other,action='flag',comment='x',expected_revision=0,request_id='e'*32)
        self.assertEqual(self.reviews.view(self.identifier,self.owner)['review']['revision'],0)

    def test_compare_and_swap_and_retry_content_are_checked(self):
        first=self.change();self.assertEqual(self.change()['review'],first['review'])
        with self.assertRaises(ReviewConflict):self.change(request_id='f'*32)
        with self.assertRaises(ReviewConflict):self.change(comment='different')
        self.assertEqual(len(self.reviews.view(self.identifier,self.owner)['review']['events']),1)

    def test_same_exact_question_family_is_blocked_including_new_capture(self):
        self.search.index_note(self.identifier,self.owner,self.profile,[1.,0.,0.])
        self.change()
        copied={**self.result,'trace_id':'next_trace'}
        later=self.store.capture(self.owner,self.conversation,'warm advection',copied,self.index)
        self.search.index_note(later['note_id'],self.owner,self.profile,[1.,0.,0.])
        result=self.search.related(self.owner,self.profile,[1.,0.,0.],self.index,exclude_trace_id='current',threshold=.65,limit=3,budget_seconds=1)
        self.assertEqual(result['items'],[])
        self.assertEqual(self.reviews.view(later['note_id'],self.owner)['review']['status'],'flagged')
        other=self.store.capture(self.other,self.conversation,'warm advection',copied,self.index)
        self.assertEqual(self.reviews.view(other['note_id'],self.other)['review']['status'],'active')

    def test_corrupted_review_cannot_reactivate_a_flagged_family(self):
        self.change()
        with self.store._connect() as db:db.execute("UPDATE note_reviews SET content='{}'")
        with self.assertRaises(ValueError):self.reviews.view(self.identifier,self.owner)
        self.search.index_note(self.identifier,self.owner,self.profile,[1.,0.,0.])
        result=self.search.related(self.owner,self.profile,[1.,0.,0.],self.index,exclude_trace_id='current',threshold=.65,limit=3,budget_seconds=1)
        self.assertEqual(result['items'],[])

    def test_invalid_values_never_append_and_comments_are_not_active_markdown(self):
        for values in ({'action':'verified'},{'comment':''},{'comment':'x'*2001},{'expected_revision':True},{'request_id':'../escape'}):
            with self.assertRaises(ValueError):self.change(**values)
        result=self.change(comment='<img src=x> [fake](https://example.invalid)')
        prefix=result['markdown'].split('# 学习笔记：',1)[0]
        self.assertIn('```text\n<img src=x> [fake](https://example.invalid)\n```',prefix)

    def test_plain_urls_and_user_fences_stay_inside_literal_annotation_block(self):
        comment='https://example.invalid ~~not formatting~~\n```\n[not a link](https://example.invalid)'
        result=self.change(comment=comment)
        prefix=result['markdown'].split('# 学习笔记：',1)[0]
        self.assertIn('````text\n'+comment+'\n````',prefix)

    def test_history_capacity_does_not_overwrite_any_events(self):
        for revision in range(64):
            self.change(expected_revision=revision,request_id=f'{revision:032x}')
        with self.assertRaises(ValueError):self.change(expected_revision=64,request_id='f'*32)
        self.assertEqual(len(self.reviews.view(self.identifier,self.owner)['review']['events']),64)


if __name__=='__main__':unittest.main()
