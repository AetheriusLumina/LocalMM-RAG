"""Regression tests for source preservation, independent audit, and gold lineage.

Fixtures are deliberately tiny and hand checked. They catch the original silent
loss of list/chart/equation blocks without needing model downloads or a GPU.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


MODULE = Path(__file__).parents[1] / "src/localmm_rag/corpus_v2.py"


def block(ident: str, kind: str, text: str = "", **kwargs) -> dict:
    return {
        "block_id": ident, "type": kind, "text": text,
        "page_idx": 0, "pdf_page": 1, "level": None,
        "html": None, "captions": [], "image_paths": [], **kwargs,
    }


def document(*blocks: dict) -> dict:
    return {
        "book": {"book_id": "weather", "title": "Example book"},
        "segment": {"segment_id": "full"},
        "source": {"pdf": "source/book.pdf", "markdown": "parsed/book.md"},
        "pages": [{"page_idx": 0, "pdf_page": 1, "blocks": list(blocks)}],
    }


class CorpusV2Tests(unittest.TestCase):
    def setUp(self):
        # An absent implementation is reported as a deliberate RED assertion.
        self.assertTrue(MODULE.is_file(), "v2 corpus builder is not implemented")
        spec = importlib.util.spec_from_file_location("corpus_v2_under_test", MODULE)
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)

    def test_directory_and_bibliography_text_keep_types_and_unverified_locators(self):
        doc = document(block('toc', 'index', 'Chapter A ... (29)'),
                       block('ref', 'ref_text', '[1] Owned author. Example title. 2020.'))
        before = copy.deepcopy(doc)
        chunks = self.api.build_chunks(doc)
        found = {bid: chunk for chunk in chunks for bid in chunk['block_ids']}
        self.assertIn('Chapter A ... (29)', found['toc']['text'])
        self.assertIn('[1] Owned author. Example title. 2020.', found['ref']['text'])
        self.assertIn('index', found['toc']['source_block_types'])
        self.assertIn('ref_text', found['ref']['source_block_types'])
        self.assertIsNone(found['toc']['printed_page_start'])
        self.assertEqual(found['toc']['pdf_page_start'], 1)
        self.assertEqual(doc, before)
        audit = self.api.audit_coverage(doc, chunks)
        self.assertTrue(audit['passed'])
        self.assertEqual(audit['input_type_counts'], {'index': 1, 'ref_text': 1})

    def test_previously_dropped_content_and_image_links_survive(self):
        doc = document(
            block("title", "paragraph_title", "Fronts", level=1),
            block("list", "list", "1. warm\n2. cold"),
            block("eq", "equation", "x = y + z"),
            block("note", "page_footnote", "Source note"),
            block("code", "code", "print('source')"),
            block("chart", "chart", "Chart values", image_paths=["images/chart.png"]),
            block("table", "table", "Table", html="<table>1</table>", image_paths=["images/table.png"]),
            block("image", "image", "", image_paths=["images/symbol.png"]),
        )
        before = copy.deepcopy(doc)
        chunks = self.api.build_chunks(doc)
        found = {bid: chunk for chunk in chunks for bid in chunk["block_ids"]}
        self.assertEqual(set(found), {"list", "eq", "note", "code", "chart", "table", "image"})
        self.assertIn("1. warm\n2. cold", found["list"]["text"])
        self.assertIn("x = y + z", found["eq"]["text"])
        self.assertEqual(found["chart"]["image_paths"], ["images/chart.png"])
        self.assertEqual(found["table"]["html"], "<table>1</table>")
        self.assertEqual(found["image"]["retrieval_modes"], ["visual"])
        self.assertEqual(found["list"]["heading_path"], ["Fronts"])
        self.assertEqual(found["list"]["heading_block_ids"], ["title"])
        self.assertEqual(doc, before, "source normalization must remain unchanged")

    def test_audit_checks_all_types_and_detects_removed_list(self):
        doc = document(block("t", "text", "paragraph"), block("l", "list", "missing evidence"))
        chunks = self.api.build_chunks(doc, target_chars=1, max_chars=50)
        chunks = [c for c in chunks if "l" not in c["block_ids"]]
        audit = self.api.audit_coverage(doc, chunks)
        self.assertFalse(audit["passed"])
        self.assertEqual(audit["missing_content_block_ids"], ["l"])
        self.assertEqual(audit["input_type_counts"], {"text": 1, "list": 1})

    def test_unknown_nonempty_type_fails_instead_of_silent_skip(self):
        doc = document(block("new", "future_parser_type", "important evidence"))
        with self.assertRaises(self.api.CorpusPolicyError) as error:
            self.api.build_chunks(doc)
        self.assertIn("new", str(error.exception))
        audit = self.api.audit_coverage(doc, [])
        self.assertFalse(audit["passed"])
        self.assertEqual(audit["unknown_nonempty_block_ids"], ["new"])

    def test_decoration_and_empty_unknown_are_explicitly_reported(self):
        doc = document(
            block("h", "header", "Running header"), block("f", "footer", "publisher"),
            block("p", "page_number", "12"), block("empty", "new_empty_type"),
            block("title", "doc_title", "Book title", level=1),
            block("body", "text", "Actual source"),
        )
        chunks = self.api.build_chunks(doc)
        audit = self.api.audit_coverage(doc, chunks)
        self.assertTrue(audit["passed"])
        policies = {r["block_id"]: r["policy"] for r in audit["blocks"]}
        self.assertEqual(policies["h"], "exclude_decoration")
        self.assertEqual(policies["f"], "exclude_decoration")
        self.assertEqual(policies["p"], "exclude_decoration")
        self.assertEqual(policies["empty"], "empty_unknown_reported")
        self.assertEqual(policies["title"], "heading_context")
        self.assertEqual(audit["accounted_input_block_count"], 6)

    def test_oversized_block_is_preserved_without_truncation(self):
        text = " evidence " * 30
        doc = document(block("long", "list", text))
        chunks = self.api.build_chunks(doc, target_chars=10, max_chars=20)
        self.assertEqual(chunks[0]["text"], text)
        self.assertTrue(chunks[0]["oversize"])
        self.assertEqual(chunks[0]["source_blocks"][0]["text_span"], [0, len(text)])
        self.assertEqual(chunks[0]["source_blocks"][0]["text_sha256"], hashlib.sha256(text.encode()).hexdigest())
        self.assertTrue(self.api.audit_coverage(doc, chunks)["passed"])

    def test_audit_detects_text_and_image_payload_corruption(self):
        doc = document(block("chart", "chart", "Evidence", image_paths=["images/a.png"]))
        chunks = self.api.build_chunks(doc)
        chunks[0]["text"] = "Ev"
        chunks[0]["image_paths"] = []
        audit = self.api.audit_coverage(doc, chunks)
        self.assertFalse(audit["passed"])
        self.assertEqual(audit["payload_mismatch_block_ids"], ["chart"])

    def test_duplicate_input_ids_fail(self):
        doc = document(block("dup", "text", "one"), block("dup", "list", "two"))
        with self.assertRaises(ValueError):
            self.api.build_chunks(doc)

    def test_gold_rebinds_by_source_blocks_and_flags_split_evidence(self):
        doc = document(block("a", "text", "First"), block("b", "text", "Second"))
        chunks = self.api.build_chunks(doc, target_chars=1, max_chars=50)
        old = [{"chunk_id": "weather_full_c000239", "block_ids": ["a", "b"]}]
        bench = {"benchmark_id": "old", "questions": [{"id": "Q", "query": "Question", "relevant_chunk_numbers": [239]}]}
        rebound, mapping = self.api.map_benchmark(bench, old, chunks)
        question = rebound["questions"][0]
        self.assertNotIn("relevant_chunk_numbers", question)
        self.assertEqual(question["relevant_chunk_ids"], [c["chunk_id"] for c in chunks])
        self.assertEqual(question["original_relevant_chunk_numbers"], [239])
        self.assertTrue(question["requires_multi_chunk_review"])
        self.assertEqual(mapping["old_chunk_mappings"][0]["source_block_ids"], ["a", "b"])
        self.assertIn("lineage", rebound["gold_status"])
        self.assertEqual(bench["questions"][0]["relevant_chunk_numbers"], [239])

    def test_gold_missing_source_block_fails_instead_of_expanding_gold(self):
        chunks = self.api.build_chunks(document(block("a", "text", "First")))
        old = [{"chunk_id": "weather_full_c000239", "block_ids": ["a", "missing"]}]
        bench = {"questions": [{"id": "Q", "relevant_chunk_numbers": [239]}]}
        with self.assertRaises(ValueError) as error:
            self.api.map_benchmark(bench, old, chunks)
        self.assertIn("missing", str(error.exception))

    def test_version_write_has_manifest_fingerprints_and_never_overwrites(self):
        with tempfile.TemporaryDirectory(dir=MODULE.parents[2] / "tests") as temp:
            book = Path(temp) / "book"
            (book / "normalized").mkdir(parents=True)
            (book / "corpus").mkdir()
            original = book / "corpus/chunks.jsonl"
            original.write_text("old corpus\n", encoding="utf-8")
            normalized = book / "normalized/document.json"
            normalized.write_text(json.dumps(document(block("a", "list", "Kept"))), encoding="utf-8")
            manifest = self.api.build_corpus(book)
            output = book / "corpus/versions/full_v2"
            self.assertTrue((output / "chunks.jsonl").is_file())
            self.assertTrue((output / "coverage.json").is_file())
            self.assertEqual(original.read_text(), "old corpus\n")
            self.assertEqual(manifest["inputs"]["normalized"]["sha256"], hashlib.sha256(normalized.read_bytes()).hexdigest())
            self.assertEqual(manifest["outputs"]["chunks.jsonl"]["sha256"], hashlib.sha256((output / "chunks.jsonl").read_bytes()).hexdigest())
            with self.assertRaises(FileExistsError):
                self.api.build_corpus(book)

    def test_output_path_cannot_overwrite_original_source_directories(self):
        with tempfile.TemporaryDirectory(dir=MODULE.parents[2] / "tests") as temp:
            book = Path(temp)
            (book / "normalized").mkdir()
            (book / "normalized/document.json").write_text(json.dumps(document(block("a", "text", "Kept"))))
            for unsafe in (book, book / "corpus", book / "normalized/subdir", book / "parsed/subdir", book / "source/subdir"):
                with self.subTest(unsafe=str(unsafe)):
                    with self.assertRaises(ValueError):
                        self.api.build_corpus(book, unsafe)

    def test_cli_failure_is_nonzero_and_does_not_create_partial_corpus(self):
        with tempfile.TemporaryDirectory(dir=MODULE.parents[2] / "tests") as temp:
            book = Path(temp) / "book"
            (book / "normalized").mkdir(parents=True)
            (book / "normalized/document.json").write_text(json.dumps(document(block("bad", "unknown", "Evidence"))))
            output = Path(temp) / "output"
            finished = subprocess.run([sys.executable, str(MODULE), "--book-root", str(book), "--output-dir", str(output)], capture_output=True, text=True)
            self.assertNotEqual(finished.returncode, 0)
            self.assertIn("bad", finished.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
