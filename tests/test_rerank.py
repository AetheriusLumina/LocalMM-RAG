"""Regression guards for truncation visibility and model-score integrity."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from localmm_rag.rerank import assemble_qwen_input, rank_scores, LocalReranker


class RerankerEvidenceTests(unittest.TestCase):
    def test_expired_budget_does_not_load_or_start_a_model(self):
        ranker=LocalReranker.__new__(LocalReranker)
        with self.assertRaises(TimeoutError):ranker.score('问题',['证据'],deadline=0)
    def test_suffix_is_reserved_and_truncation_is_reported(self):
        item = assemble_qwen_input([1, 2, 3, 4, 5, 6], [10, 11], [90, 91], 7)
        self.assertIsInstance(item, dict)
        self.assertEqual(item["input_ids"], [10, 11, 1, 2, 3, 90, 91])
        self.assertEqual(item["original_tokens"], 10)
        self.assertTrue(item["truncated"])

    def test_short_evidence_is_preserved_without_truncation(self):
        item = assemble_qwen_input([1, 2], [10], [90], 10)
        self.assertIsInstance(item, dict)
        self.assertEqual(item["input_ids"], [10, 1, 2, 90])
        self.assertFalse(item["truncated"])

    def test_impossible_prompt_budget_fails(self):
        with self.assertRaises(ValueError):
            assemble_qwen_input([1], [10, 11], [90, 91], 4)

    def test_ranking_uses_scores_and_deterministic_ties(self):
        self.assertEqual(rank_scores(["z", "a", "gold"], [0.2, 0.2, 0.9]), ["gold", "a", "z"])

    def test_score_count_mismatch_fails(self):
        with self.assertRaises(ValueError):
            rank_scores(["a", "b"], [0.1])

    def test_nonfinite_scores_and_duplicate_ids_fail(self):
        with self.assertRaises(ValueError):
            rank_scores(["a"], [float("nan")])
        with self.assertRaises(ValueError):
            rank_scores(["a", "a"], [0.1, 0.2])


if __name__ == "__main__":
    unittest.main()
