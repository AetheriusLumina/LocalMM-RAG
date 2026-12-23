"""Formatting recovery must not relax source/review validation."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from localmm_rag import evidence


class AnswerDeliveryTests(unittest.TestCase):
    def test_known_attached_file_link_becomes_text_while_citations_remain(self):
        self.assertTrue(hasattr(evidence, 'normalize_attachment_links'))
        original = {'status': 'partial', 'answer': '有据解释。[E1]\n[原图](/mnt/d/job/page_1.png) [E1]'}
        normalized, audit = evidence.normalize_attachment_links(original, ['/mnt/d/job/page_1.png'])
        result = evidence.validate_answer(normalized, ['E1'])
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['answer'], '有据解释。[E1]\n原图 [E1]')
        self.assertEqual(original['answer'], '有据解释。[E1]\n[原图](/mnt/d/job/page_1.png) [E1]')
        self.assertEqual(audit['removed_attachment_links'], 1)

    def test_link_recovery_cannot_hide_unknown_citations_or_external_links(self):
        self.assertTrue(hasattr(evidence, 'normalize_attachment_links'))
        for text in ('事实[E99] [图](/mnt/d/job/page_1.png)',
                     '事实[E1] [图](https://invalid.example/a.png)',
                     '事实[E1] [图](/mnt/d/other/page_1.png)'):
            with self.subTest(text=text):
                normalized, _ = evidence.normalize_attachment_links({'status': 'partial', 'answer': text}, ['/mnt/d/job/page_1.png'])
                with self.assertRaises(ValueError): evidence.validate_answer(normalized, ['E1'])

    def test_equation_output_request_needs_original_but_definition_stays_local(self):
        from localmm_rag.engine import requires_visual
        self.assertTrue(requires_visual('锋面是什么，形成公式是什么'))
        self.assertTrue(requires_visual('请写出锋面坡度公式'))
        self.assertFalse(requires_visual('什么是冷锋？'))
