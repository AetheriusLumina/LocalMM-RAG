"""Explicit old-turn focus conveys intent, never source evidence or an answer."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from localmm_rag.conversation import SYSTEM, resolve_question, validate_conversation


class ConversationFocusTests(unittest.TestCase):
    def test_dify_encode_preserves_valid_focus_and_rejects_invalid_values(self):
        import importlib.util
        root = Path(__file__).resolve().parents[1]
        builder_path = root / 'build_user_chatflow.py'
        if not builder_path.is_file():
            builder_path = root / 'deploy/dify/build_user_chatflow.py'
        spec = importlib.util.spec_from_file_location('hist_builder', builder_path)
        builder = importlib.util.module_from_spec(spec); spec.loader.exec_module(builder)
        namespace = {}; exec(builder.ENCODE, namespace)
        value = self.context()
        output = json.loads(namespace['main']('为什么？', conversation_context_json=json.dumps(value))['payload'])
        self.assertEqual(output['conversation'], value)
        for focus in (True, -1, 2, '0', None):
            value['focus_pair'] = focus
            with self.subTest(focus=focus), self.assertRaises(ValueError):
                namespace['main']('为什么？', conversation_context_json=json.dumps(value))

    def context(self):
        return {'messages': [
            {'role': 'user', 'content': '北半球风向由低到高的转向说明什么？'},
            {'role': 'assistant', 'content': '旧说法不一定正确，需重新核验。'},
            {'role': 'user', 'content': '什么是雷达回波？'},
            {'role': 'assistant', 'content': '另一主题的旧回答。'},
        ], 'omitted_messages': 100, 'focus_pair': 0}

    def test_accepts_optional_bounded_pair_index_and_copies_originals(self):
        value = self.context()
        result = validate_conversation(value)
        self.assertEqual(result, value)
        result['messages'][0]['content'] = 'mutated'
        self.assertNotEqual(result, value)

    def test_rejects_bool_out_of_range_and_missing_target(self):
        for focus in (True, False, -1, 2, '0', None, 0.5):
            value = self.context(); value['focus_pair'] = focus
            with self.subTest(focus=focus), self.assertRaises(ValueError):
                validate_conversation(value)
        with self.assertRaises(ValueError):
            validate_conversation({'messages': [], 'omitted_messages': 0, 'focus_pair': 0})

    def test_tells_resolver_the_explicit_focus_without_reordering_or_promoting_old_answers(self):
        calls = []
        def generate(system, user, **kwargs):
            calls.append((system, json.loads(user)))
            return {'content': json.dumps({'action': 'resolved', 'query': '北半球500 hPa风向由低到高的转向说法有什么依据？', 'reason': '用户选中第0对'})}
        record = {}
        result = resolve_question('那它在500 hPa的依据是什么？', self.context(), SimpleNamespace(generate=generate), record, current_books=['current-only'])
        self.assertIn('500', result)
        self.assertIn('focus_pair', calls[0][0])
        self.assertIn('显式选中', calls[0][0])
        self.assertEqual(calls[0][1]['history'], {'messages': self.context()['messages'][:2], 'focus_pair': 0})
        self.assertEqual(record['conversation']['intent_input_policy'], 'explicit_selected_pair_only')
        self.assertEqual(calls[0][1]['current_books'], ['current-only'])
        self.assertEqual(record['conversation']['context'], self.context())
        self.assertEqual(len(calls), 1)

    def test_without_focus_keeps_existing_system_prompt_and_explicit_new_topic(self):
        systems = []
        def generate(system, user, **kwargs):
            systems.append(system)
            return {'content': json.dumps({'action': 'standalone', 'query': '什么是海风？', 'reason': '换题'})}
        value = self.context(); value.pop('focus_pair')
        self.assertEqual(resolve_question('什么是海风？', value, SimpleNamespace(generate=generate), {}), '什么是海风？')
        self.assertEqual(systems, [SYSTEM])

    def test_focus_cannot_turn_unavailable_generation_into_a_factual_answer(self):
        def fail(*args, **kwargs):
            raise TimeoutError('local unavailable')
        record = {}
        self.assertIsNone(resolve_question('那它为什么？', self.context(), SimpleNamespace(generate=fail), record))
        self.assertEqual(record['conversation']['action'], 'clarify')


if __name__ == '__main__':
    unittest.main()
