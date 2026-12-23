"""Visual observations must remain attached to the actual provided source IDs."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.vision import validate_observations


class VisionTests(unittest.TestCase):
    def test_local_page_receipt_marks_only_the_displayed_source_and_page(self):
        import hashlib,json
        from unittest.mock import Mock
        from localmm_rag.vision import read_local_uploads
        from localmm_rag.engine import RagEngine
        generator=Mock(local_vision=True)
        answer=dict(status='answered',claims=[dict(text='见右侧。',evidence_ids=['E1'])])
        generator.generate.return_value={'content':json.dumps(answer),'request':{'messages':[{}]}}
        source=[dict(id='E1',pdf_pages=[9,10],book_ref='a'),dict(id='E2',pdf_pages=[9,9],book_ref='b')]
        page=dict(path=__file__,sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  book_ref='a',pdf_page=9,evidence_ids=['E1'])
        record=dict(allow_codex=False,answer_attempts=[])
        bound,result=read_local_uploads(generator,record,'标号在哪里？',source,[],'',None,pages=[page])
        self.assertEqual(result['status'],'partial')
        self.assertNotIn('attached_pdf_pages',source[0])
        self.assertEqual(bound[0]['attached_pdf_pages'],[9])
        self.assertEqual(bound[1]['attached_pdf_pages'],[])
        self.assertEqual(record['evidence'],bound)
        engine=RagEngine.__new__(RagEngine)
        label=engine._attached_page_markdown(record['images'],bound,'')
        self.assertIn('引用 [E1] 的 PDF页10 未附原页图片',label)
        self.assertIn('引用 [E2] 的 PDF页9 未附原页图片',label)
        with self.assertRaises(ValueError):
            read_local_uploads(generator,record,'检查',source,[],'',None,pages=[dict(page,evidence_ids=['E2'])])

    def test_unknown_source_or_missing_fields_are_rejected(self):
        for raw in [{'observations':[{'evidence_id':'E99','readable_text':[],'visible_shapes':[],'unreadable':[]}]}, {'observations':[{'evidence_id':'E1'}]}]:
            with self.assertRaises(ValueError):validate_observations(raw,['E1'])

    def test_literal_observation_retains_its_source_and_uncertainty(self):
        raw={'observations':[{'evidence_id':'E1','readable_text':['脚注文字'],'visible_shapes':['半圆形'],'unreadable':['某小字']} ]}
        self.assertEqual(validate_observations(raw,['E1']),raw['observations'])
