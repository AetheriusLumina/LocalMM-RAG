"""Checked facts cannot silently attach to a different corpus or source block."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.annotations import validate_annotations
from copy import deepcopy


class AnnotationTests(unittest.TestCase):
    def test_source_identity_and_block_lineage_are_required(self):
        raw={'corpus_sha256':'c','source_pdf_sha256':'p','records':[{'chunk_id':'x','source_block_ids':['b'],'pdf_page':81,'source_image_sha256':'a'*64,'checked_facts':['事实']}]}
        chunks={'x':{'block_ids':['b'],'pdf_page_start':81,'pdf_page_end':81}}
        checked={('x',81):{'a'*64}}
        self.assertEqual(validate_annotations(raw,'c','p',chunks,checked)['x']['checked_facts'],['事实'])
        with self.assertRaises(ValueError):validate_annotations(raw,'changed','p',chunks)
        with self.assertRaises(ValueError):validate_annotations(raw,'c','p',{'x':{'block_ids':['other']}})

    def test_wrong_page_and_missing_image_identity_cannot_be_checked_facts(self):
        chunks={'x':{'block_ids':['b'],'pdf_page_start':81,'pdf_page_end':81}}
        base={'corpus_sha256':'c','source_pdf_sha256':'p','records':[{'chunk_id':'x','source_block_ids':['b'],'pdf_page':9999,'checked_facts':['事实']}]}
        with self.assertRaises(ValueError):validate_annotations(base,'c','p',chunks)
        raw=deepcopy(base);raw['records'][0]['pdf_page']=81
        with self.assertRaises(ValueError):validate_annotations(raw,'c','p',chunks)

    def test_image_must_be_verified_for_the_same_chunk_and_page(self):
        raw={'corpus_sha256':'c','source_pdf_sha256':'p','records':[{'chunk_id':'x','source_block_ids':['b'],'pdf_page':81,'source_image_sha256':'a'*64,'checked_facts':['事实']}]}
        chunks={'x':{'block_ids':['b'],'pdf_page_start':81,'pdf_page_end':81}}
        for checked in [{}, {('other',81):{'a'*64}}, {('x',81):{'b'*64}}]:
            with self.assertRaises(ValueError):validate_annotations(raw,'c','p',chunks,checked)
