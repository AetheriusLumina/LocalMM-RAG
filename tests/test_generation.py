"""Planner outputs are untrusted hypotheses, never source evidence."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from localmm_rag.generation import validate_plan, chat_payload, InferenceError, LocalGenerator
from unittest.mock import patch


class GenerationTests(unittest.TestCase):
    def test_original_query_is_preserved_and_expansions_are_deduplicated(self):
        plan=validate_plan({"queries":["CAPE和PWAT怎么标注？","CAPE和PWAT怎么标注？"],"ambiguity":""}, "原问题")
        self.assertEqual(plan["queries"], ["原问题","CAPE和PWAT怎么标注？"])

    def test_malformed_or_unbounded_plans_fail(self):
        for plan in ({"queries":"not a list"}, {"queries":["x"]*5}, {"queries":[7]}, {"queries":["x"*501]}, {"queries":["x"],"ambiguity":7}):
            with self.assertRaises(ValueError):
                validate_plan(plan,"问题")

    def test_raw_image_is_actually_attached_to_user_message(self):
        payload=chat_payload("model", "规则", "看图", images=["aGVsbG8="])
        self.assertEqual(payload["messages"][-1]["images"], ["aGVsbG8="])
        self.assertIs(payload["stream"], False)
        self.assertIs(payload["think"], False)

    def test_failed_inference_preserves_request_and_raw_response(self):
        error=InferenceError({"request":{"model":"test"},"response":{"done_reason":"length"}})
        self.assertEqual(error.trace["response"]["done_reason"], "length")

    def test_changed_model_alias_fails_before_generating_under_wrong_identity(self):
        with patch('localmm_rag.generation.api_json',side_effect=[{'models':[{'name':'m','digest':'a'}]}, {'models':[{'name':'m','digest':'b'}]}]) as api:
            generator=LocalGenerator(model='m')
            with self.assertRaises(ValueError):generator.generate('规则','问题')
        self.assertEqual(api.call_count,2)

    def test_post_inference_alias_change_preserves_completed_raw_response(self):
        tags=lambda digest:{'models':[{'name':'m','digest':digest}]}
        response={'done':True,'done_reason':'stop','message':{'content':'answer'}}
        with patch('localmm_rag.generation.api_json',side_effect=[tags('a'),tags('a'),response,tags('b')]):
            generator=LocalGenerator(model='m')
            with self.assertRaises(InferenceError) as caught:generator.generate('规则','问题')
        self.assertEqual(caught.exception.trace['response'],response)

