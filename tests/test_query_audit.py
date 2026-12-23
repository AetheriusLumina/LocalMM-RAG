"""Full-score persistence is distinct from bounded TopK result visibility."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

BACKEND=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BACKEND/'src'))


class QueryAuditTests(unittest.TestCase):
    def test_library_audit_retains_original_query_vector_and_all_source_scores(self):
        from localmm_rag.query_audit import RetainedLibraryEngine
        base=Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS') or BACKEND/'.test-artifacts/query-audit')
        root=base/uuid.uuid4().hex;root.mkdir(parents=True,exist_ok=False)
        engine=RetainedLibraryEngine.__new__(RetainedLibraryEngine);engine.work_root=root
        index=SimpleNamespace(query_cache={'问题':[1.,0.]},ids=['a','b','c'],vectors=[[1.,0.],[0.,1.],[-1.,0.]],
            bm=SimpleNamespace(get_scores=lambda q:[3.,0.,1.]),bm_ids=['a','b','c'],source_sha='s',
            manifest={'model':'fake-test-only'})
        profile={'book_id':'book','version':'v1','source_sha256':'p','book_ref':'book@v1'}
        engine.index=SimpleNamespace(members=[(profile,index)])
        with patch('localmm_rag.engine.RagEngine.retrieve',return_value={'selected_ids':['a']}):
            result=engine.retrieve('问题')
        metadata=result['private_raw_query_audit']
        audit=json.loads(Path(metadata['path']).read_text(encoding='utf-8'))
        self.assertEqual(audit['books'][0]['query_vector'],[1.,0.])
        self.assertEqual(len(audit['books'][0]['dense_all_scores']),3)
        self.assertEqual(len(audit['books'][0]['bm25_all_scores']),3)
        self.assertEqual(audit['books'][0]['dense_all_scores'][0],{'chunk_id':'a','score':1.0})
        self.assertTrue(audit['retrieval_completed'])

    def test_failed_query_retains_a_checkpoint_without_fabricating_vector(self):
        from localmm_rag.query_audit import RetainedLibraryEngine
        base=Path(os.environ.get('LOCALMM_BOOK_TEST_ARTIFACTS') or BACKEND/'.test-artifacts/query-audit')
        root=base/uuid.uuid4().hex;root.mkdir(parents=True,exist_ok=False)
        engine=RetainedLibraryEngine.__new__(RetainedLibraryEngine);engine.work_root=root
        index=SimpleNamespace(query_cache={},source_sha='s',manifest={})
        profile={'book_id':'book','version':'v1','source_sha256':'p','book_ref':'book@v1'}
        engine.index=SimpleNamespace(members=[(profile,index)])
        with patch('localmm_rag.engine.RagEngine.retrieve',side_effect=RuntimeError('embed failed')):
            with self.assertRaisesRegex(RuntimeError,'embed failed') as caught:engine.retrieve('问题')
        audit=json.loads(Path(caught.exception.query_audit['path']).read_text(encoding='utf-8'))
        self.assertFalse(audit['retrieval_completed'])
        self.assertFalse(audit['books'][0]['query_embedding_completed'])
        self.assertNotIn('query_vector',audit['books'][0])


if __name__=='__main__':unittest.main()
