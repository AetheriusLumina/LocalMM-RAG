"""Notes preserve host source identity; model status never certifies a learned fact."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))


class LearningNotesTests(unittest.TestCase):
    def setUp(self):
        from localmm_rag import learning_notes
        self.module=learning_notes
        self.folder=Path(tempfile.mkdtemp(prefix='notes_',dir=self.artifacts()))
        self.store=learning_notes.NotesStore(self.folder)
        self.owner='11111111-1111-4111-8111-111111111111'
        self.other='22222222-2222-4222-8222-222222222222'
        self.source={'chunk_id':'bookref::chunk1','original_chunk_id':'chunk1',
          'book_id':'book_a','version':'v1','book_ref':'bookref','book_title':'Test book',
          'source_sha256':'a'*64,'source_kind':'pdf','locator_kind':'pdf_page',
          'pdf_page_start':12,'pdf_page_end':13,'semantic_text':'Only a source excerpt, not model truth.',
          'content_type':'text','image_paths':[]}
        self.index=SimpleNamespace(chunks={self.source['chunk_id']:self.source})
        self.result={'status':'answered','trace_id':'trace_1','answer':'Draft with $x^2$ [E1].',
          'sources':[{'id':'E1','chunk_id':self.source['chunk_id'],'original_chunk_id':'chunk1',
            'book_id':'book_a','version':'v1','source_sha256':'a'*64,'pdf_pages':[12,13]}]}

    @staticmethod
    def artifacts():
        import os
        root=Path(__file__).resolve().parents[1]
        default=root/'.test-artifacts/learning-notes'
        path=Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS',default))
        path.mkdir(parents=True,exist_ok=True);return path

    def capture(self,**kwargs):
        return self.store.capture(self.owner,'33333333-3333-4333-8333-333333333333','What is this?',
                                  self.result,self.index,**kwargs)

    def test_record_is_persistent_idempotent_and_always_unverified(self):
        note=self.capture();again=self.capture()
        self.assertEqual(note['note_id'],again['note_id'])
        reopened=self.module.NotesStore(self.folder)
        record=reopened.get(note['note_id'],self.owner)
        self.assertEqual(record['state'],'draft')
        self.assertIn('$x^2$',record['markdown'])
        self.assertIn('未经独立核验',record['markdown'])
        self.assertEqual(record['sources'][0]['text_sha256'],hashlib.sha256(self.source['semantic_text'].encode()).hexdigest())
        self.assertTrue((self.folder/'markdown'/self.owner/(note['note_id']+'.md')).is_file())

    def test_owner_cannot_read_or_resolve_another_person_note(self):
        note=self.capture()
        with self.assertRaises(KeyError):self.store.get(note['note_id'],self.other)
        with self.assertRaises(KeyError):self.store.originals(note['note_id'],self.other,self.index)

    def test_exact_sources_resolve_and_mutated_text_or_pages_are_rejected(self):
        note=self.capture()
        self.assertEqual(self.store.originals(note['note_id'],self.owner,self.index)[0]['text'],self.source['semantic_text'])
        for key,value in [('semantic_text','Changed'),('pdf_page_start',99),('source_sha256','b'*64),('version','v2')]:
            previous=self.source[key];self.source[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):self.store.originals(note['note_id'],self.owner,self.index)
            self.source[key]=previous

    def test_pending_is_not_resolved_and_unsuccessful_or_temporary_turns_are_not_shared(self):
        self.result['status']='partial'
        note=self.capture();self.assertEqual(self.store.get(note['note_id'],self.owner)['state'],'pending')
        for status in ('cancelled','error','insufficient','clarify'):
            self.result['status']=status
            self.assertIsNone(self.capture())
        self.result['status']='answered'
        self.assertIsNone(self.capture(has_temporary_images=True))

    def test_reused_trace_cannot_silently_change_a_question_or_answer(self):
        self.capture();self.result['answer']='Different claim [E1].'
        with self.assertRaises(ValueError):self.capture()

    def test_unknown_citation_and_forged_page_never_create_a_note(self):
        self.result['sources'][0]['pdf_pages']=[99,99]
        with self.assertRaises(ValueError):self.capture()
        self.result['sources'][0]['pdf_pages']=[12,13]
        self.result['answer']='Unknown [E2].'
        with self.assertRaises(ValueError):self.capture()

    def test_note_file_cannot_override_the_canonical_record(self):
        note=self.capture();path=self.folder/'markdown'/self.owner/(note['note_id']+'.md')
        path.write_text('Injected source and fake page',encoding='utf-8')
        record=self.store.get(note['note_id'],self.owner)
        self.assertNotIn('Injected',record['markdown'])

    def test_study_excerpt_preserves_complete_body_and_full_export(self):
        body = '气压为 1003.5 hPa [E1]。\n\n前提是核对周围气压。 [E1]'
        self.result['answer'] = body + '\n\n来源与展示附录。'
        note = self.capture(study_body=body)
        record = self.store.get(note['note_id'], self.owner)
        self.assertEqual(record['study_excerpt'], body)
        self.assertEqual(record['answer'], self.result['answer'])
        self.assertIn('来源与展示附录。', record['markdown'])
        self.assertEqual(self.capture(study_body=body)['note_id'], note['note_id'])

    def test_old_record_and_mismatched_excerpt_keep_the_full_draft(self):
        old = self.capture()
        self.assertNotIn('study_excerpt', self.store.get(old['note_id'], self.owner))
        self.result['trace_id'] = 'other_trace'
        note = self.capture(study_body='Unrelated statement [E1].')
        self.assertNotIn('study_excerpt', self.store.get(note['note_id'], self.owner))

    def test_pending_excerpt_omits_navigation_only_citations(self):
        extra_chunk = dict(self.source, chunk_id='bookref::chunk2', original_chunk_id='chunk2')
        extra_source = dict(self.result['sources'][0], id='E2', chunk_id=extra_chunk['chunk_id'],
                            original_chunk_id='chunk2')
        self.index.chunks[extra_chunk['chunk_id']] = extra_chunk
        self.result['sources'].append(extra_source)
        body = '待核验草稿。文字证据支持这一点 [E1]。'
        self.result.update(status='partial', delivery_status='degraded', answer=body + '\n\n候选原页 [E2]。')
        note = self.store.get(self.capture(study_body=body)['note_id'], self.owner)
        self.assertEqual(note['state'], 'pending')
        self.assertEqual(note['study_excerpt'], body)
        self.assertIn('候选原页 [E2]', note['markdown'])


if __name__=='__main__':unittest.main()
