"""Lossless transport encoding must never discard navigation or evidence."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from localmm_rag import rescue


class CompactInputTests(unittest.TestCase):
    def test_small_navigation_does_not_expand_just_to_use_a_table(self):
        source={'navigation':{'candidates':[{'id':'P1','pdf_page':1}]},'evidence':[]}
        encode=getattr(rescue,'compact_codex_input',None)
        self.assertIsNotNone(encode)
        wire,_=encode(json.dumps(source))
        self.assertLessEqual(len(wire),len(json.dumps(source,separators=(',',':'))))

    def test_wire_input_retains_formula_text_all_candidates_and_future_fields(self):
        body = {'question': '解释公式和图例', 'evidence': [{'id': 'E1', 'text': r'$\omega=Dp/Dt$，单位Pa/s', 'extra': [None, False]}],
                'navigation': {'navigation_only': True, 'candidates': [
                    {'id': f'P{i}', 'document': 0, 'pdf_page': i + 1, 'chapter': [0, 1],
                     'captions': [], 'preview': '完整的原文片段' * 8, 'routes': ['dense'], 'future_field': {'value': i}}
                    for i in range(20)], 'chapter_outline': [[0, [0, 1], 1, 20]], 'selection': {'reason': '保持选择'}}}
        original = deepcopy(body)
        encode = getattr(rescue, 'compact_codex_input', None)
        self.assertIsNotNone(encode, 'lossless input encoder is not implemented')
        wire, audit = encode(json.dumps(body, ensure_ascii=False))
        packet = json.loads(wire)
        restored = rescue.restore_compact_navigation(packet['navigation'])
        self.assertEqual(restored, original['navigation'])
        self.assertEqual(packet['evidence'], original['evidence'])
        self.assertEqual(body, original)
        self.assertLess(len(wire), len(json.dumps(body, ensure_ascii=False)))
        self.assertTrue(audit['roundtrip_equal'])
        self.assertEqual(audit['candidate_count'], 20)

    def test_unusual_shapes_and_non_json_input_remain_available(self):
        encode = getattr(rescue, 'compact_codex_input', None)
        self.assertIsNotNone(encode, 'lossless input encoder is not implemented')
        self.assertEqual(encode('普通问题')[0], '普通问题')
        for navigation in [None, {}, {'candidates': []},
                           {'candidates': [{'id': 'P1'}, {'id': 'P2', 'new': '保留'}]},
                           {'candidates': [{'id': 'P1'}], 'candidate_columns': ['already present']}]:
            source = {'navigation': navigation, 'evidence': ['所有内容']}
            wire, _ = encode(json.dumps(source, ensure_ascii=False))
            result = json.loads(wire)
            if isinstance(result.get('navigation'), dict) and result['navigation'].get('candidate_encoding') == 'rows-v1':
                result['navigation'] = rescue.restore_compact_navigation(result['navigation'])
            self.assertEqual(result, source)
