"""Response validation must reject fabricated citations and unsafe asset paths."""
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from localmm_rag.evidence import validate_answer, allowed_assets, evidence_bundle, checked_asset_bytes
import hashlib


class EvidenceTests(unittest.TestCase):
    def test_unknown_citation_fails_before_presenting_answer(self):
        with self.assertRaises(ValueError):
            validate_answer({'status':'answered','answer':'答案','evidence_ids':['E99']},['E1'])

    def test_answered_requires_source_but_insufficient_allows_none(self):
        with self.assertRaises(ValueError):
            validate_answer({'status':'answered','answer':'无源断言','evidence_ids':[]},['E1'])
        result=validate_answer({'status':'insufficient','answer':'教材未找到支持证据。','evidence_ids':[]},['E1'])
        self.assertEqual(result['status'],'insufficient')

    def test_assets_are_allowlisted_existing_files_below_parsed_root(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            root=Path(directory)
            image=root/'images/a.jpg';image.parent.mkdir();image.write_bytes(b'jpeg test')
            chunks=[{'image_paths':['images/a.jpg','../private.jpg','images/missing.jpg']}]
            assets=allowed_assets(chunks,root)
            self.assertEqual(len(assets),1)
            self.assertEqual(next(iter(assets.values())),image.resolve())

    def test_source_pages_are_taken_from_chunk_without_invented_printed_page(self):
        chunk={'chunk_id':'c','semantic_text':'正文','pdf_page_start':81,'pdf_page_end':81,'printed_page_start':None,'image_paths':[]}
        bundle=evidence_bundle([chunk])
        self.assertEqual(bundle[0]['pdf_pages'],[81,81])
        self.assertNotIn('printed_page',bundle[0])

    def test_unknown_inline_citation_and_mismatched_declared_ids_fail(self):
        for text,ids in [('结论[E99]',['E1']),('结论[E1]',['E2']),('没有引用',['E1'])]:
            with self.assertRaises(ValueError):
                validate_answer({'status':'answered','answer':text,'evidence_ids':ids},['E1','E2'])

    def test_model_images_and_external_links_are_rejected(self):
        for image in ['![图](https://invalid.example/a.png)','<img src="http://invalid.example/a">','[链接](https://invalid.example/)']:
            with self.assertRaises(ValueError):
                validate_answer({'status':'answered','answer':'结论[E1]'+image,'evidence_ids':['E1']},['E1'])

    def test_compound_inline_citation_is_valid_but_unknown_group_member_fails(self):
        result=validate_answer({'status':'answered','answer':'结论 [E1, E2]。','evidence_ids':['E1','E2']},['E1','E2'])
        self.assertEqual(result['evidence_ids'],['E1','E2'])
        with self.assertRaises(ValueError):
            validate_answer({'status':'answered','answer':'结论 [E1, E99]。','evidence_ids':['E1']},['E1'])

    def test_control_character_from_broken_latex_json_escape_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_answer({'status':'answered','answer':'公式 $\theta_w$ [E1]','evidence_ids':['E1']},['E1'])

    def test_inline_references_can_be_the_only_source_list(self):
        result=validate_answer({'status':'answered','answer':'结论 [E1]。'},['E1'])
        self.assertEqual(result['evidence_ids'],['E1'])

    def test_unsupported_citation_group_and_all_model_links_are_rejected(self):
        for text in ['事实[E1]，追加[E1;E99]。','事实[E1][链接](javascript:alert(1))','事实[E1][链接](/relative)']:
            with self.assertRaises(ValueError):
                validate_answer({'status':'answered','answer':text},['E1'])

    def test_changed_or_deleted_assets_cannot_be_sent_under_old_hash(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            path=Path(directory)/'a.jpg';path.write_bytes(b'old')
            expected=hashlib.sha256(b'old').hexdigest()
            self.assertEqual(checked_asset_bytes(path,expected),b'old')
            path.write_bytes(b'new')
            with self.assertRaises(ValueError):checked_asset_bytes(path,expected)
            path.unlink()
            with self.assertRaises(FileNotFoundError):checked_asset_bytes(path,expected)
