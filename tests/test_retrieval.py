"""Ranking must reject corrupt vectors and retain single-route evidence."""
import sys
from pathlib import Path
import unittest
import numpy as np
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from localmm_rag.retrieval import vector_ranking, candidate_union


class RetrievalTests(unittest.TestCase):
    def test_cosine_order_and_tie_break_are_deterministic(self):
        rows = vector_ranking(["b", "a", "c"], np.array([[1.,0.],[1.,0.],[0.,1.]]), [1.,0.], 3)
        self.assertEqual([row["chunk_id"] for row in rows], ["a", "b", "c"])
        self.assertAlmostEqual(rows[0]["score"], 1.)

    def test_zero_or_nonfinite_query_is_not_ranked(self):
        for query in ([0.,0.], [float("nan"),1.]):
            with self.assertRaises(ValueError):
                vector_ranking(["a"], np.array([[1.,0.]]), query, 1)

    def test_invalid_dimensions_or_duplicate_ids_fail(self):
        for ids, values in [(["a"], np.ones((2,2))), (["a","a"], np.ones((2,2)))]:
            with self.assertRaises(ValueError):
                vector_ranking(ids, values, [1.,0.], 3)

    def test_union_keeps_unique_lexical_result_and_all_provenance(self):
        dense=[{"chunk_id":"a","score":.7},{"chunk_id":"b","score":.6}]
        lexical=[{"chunk_id":"c","score":9.},{"chunk_id":"a","score":8.}]
        result=candidate_union({"dense":dense,"bm25":lexical})
        self.assertEqual(set(result), {"a","b","c"})
        self.assertEqual(result["a"]["routes"]["bm25"]["rank"], 2)
        self.assertEqual(result["c"]["routes"]["bm25"]["score"], 9.)

    def test_runtime_index_loader_rejects_invalid_numbers_before_ready_registration(self):
        # Reuse authored actual NPZ files, then alter only numerical contents.
        from test_book_runtime import BookRuntimeTests
        from localmm_rag.retrieval import RetrievalIndex
        fixture = BookRuntimeTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        from localmm_rag.indexing import index_signature, TOKENIZER_VERSION
        book = fixture.book()
        corpus = Path(book['book_root'])/'corpus'
        corpus_sha = book['manifest']['artifacts']['corpus']['sha256']
        bm = corpus/'indices/bm25'; dense_dir = corpus/'indices/dense_bge_m3_ctx8192_batch8192'
        bm.mkdir(parents=True); dense_dir.mkdir(parents=True)
        (bm/'bm25_index.jsonl').write_text('\n'.join(json.dumps({'chunk_id': cid, 'tokens': ['authored', cid]}) for cid in ['c0', 'c1']))
        (bm/'manifest.json').write_text(json.dumps({'source_sha256': corpus_sha, 'tokenizer': TOKENIZER_VERSION, 'k1': 1.5, 'b': .75}))
        signature = index_signature(corpus_sha, 'a'*64, ['c0', 'c1'], 8192, 8192)
        dense = dense_dir/'dense_index.npz'
        np.savez_compressed(dense, chunk_ids=np.asarray(['c0', 'c1']), vectors=np.eye(2, dtype=np.float32), signature=np.asarray(signature))
        (dense_dir/'manifest.json').write_text(json.dumps({'source_sha256': corpus_sha, 'dimensions': 2,
            'model_digest': 'a'*64, 'embedding_options': {'num_ctx': 8192, 'num_batch': 8192}, 'signature': signature}))
        RetrievalIndex(corpus)  # A valid numerical matrix must still load.
        with np.load(dense, allow_pickle=False) as saved: original = dict(saved)
        for value in (float('nan'), float('inf'), 0., 3e38):
            with self.subTest(value=value):
                changed = {**original, 'vectors': np.full_like(original['vectors'], value)}
                np.savez_compressed(dense, **changed)
                with self.assertRaises(ValueError): RetrievalIndex(corpus)

