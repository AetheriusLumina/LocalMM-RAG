"""Build a new, auditable corpus without changing the frozen v1 corpus.

The payload layout and heading-aware grouping adapt the established
``workspace/tools/build_chunks.py`` make_chunk logic. Unlike that legacy CLI,
every normalized input type receives an explicit policy and every source block
is audited independently against the emitted payload. No model is involved.

Usage from a checkout (stdlib only)::

    python corpus_v2.py --book-root PATH --benchmark PATH_TO_FROZEN_BENCHMARK

The default output is BOOK/corpus/versions/full_v2. An existing output directory
is never reused. Gold rebinding records source lineage, not new relevance labels.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys


VERSION = "full_v2"
# MinerU also emits textual contents directories (index) and bibliography
# entries (ref_text). Preserve their original labels and complete payloads;
# numbers inside a directory remain text, never verified PDF-page locators.
# Bibliographic references do not authorize fetching another document.
BODY_TYPES = frozenset({"text", "list", "equation", "page_footnote", "code", "index", "ref_text"})
VISUAL_TYPES = frozenset({"table", "image", "chart"})
HEADING_TYPES = frozenset({"paragraph_title", "doc_title"})
DECORATION_TYPES = frozenset({"header", "footer", "page_number"})


class CorpusPolicyError(ValueError):
    """An input type has meaningful payload but no reviewed preservation policy."""


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _unique(values) -> list:
    # Keep source order: it is meaningful for figures, provenance, and tie breaks.
    return list(dict.fromkeys(values))


def _blocks(document: dict) -> list[dict]:
    return [block for page in document.get("pages", []) for block in page.get("blocks", [])]


def _has_payload(block: dict) -> bool:
    return bool(str(block.get("text") or "").strip() or str(block.get("html") or "").strip()
                or any(str(c).strip() for c in block.get("captions", [])) or block.get("image_paths"))


def _policy(block: dict) -> str:
    kind = block.get("type") or "unknown"
    if kind in DECORATION_TYPES:
        return "exclude_decoration"
    if kind in HEADING_TYPES:
        return "heading_context"
    if kind in BODY_TYPES or kind in VISUAL_TYPES:
        return "retain_content" if _has_payload(block) else "empty_content_reported"
    return "unknown_nonempty" if _has_payload(block) else "empty_unknown_reported"


def _source_record(block: dict) -> dict:
    text = str(block.get("text") or "")
    result = {"block_id": block["block_id"], "type": block.get("type") or "unknown",
            "pdf_page": int(block["pdf_page"]), "page_idx": int(block["page_idx"]),
            "bbox": block.get("bbox"), "source_index": block.get("source_index"),
            "text_span": [0, len(text)], "text_sha256": _sha(text.encode("utf-8"))}
    if block.get('locator_status') == 'candidate_only':
        result.update({key: copy.deepcopy(block[key]) for key in
            ('candidate_pdf_pages','locator_status','native_ast_pointer','native_node_sha256')})
    return result


def _make_chunk(document: dict, sequence: int, blocks: list[dict], headings: list[dict],
                content_type: str, max_chars: int) -> dict:
    """Retain complete blocks; the limit controls grouping and never truncates."""
    book, segment, source = document["book"], document["segment"], document["source"]
    text = "\n\n".join(str(b.get("text") or "") for b in blocks if str(b.get("text") or "").strip())
    images = _unique(p for b in blocks for p in b.get("image_paths", []))
    captions = _unique(c for b in blocks for c in b.get("captions", []) if str(c).strip())
    html = "\n".join(str(b["html"]) for b in blocks if b.get("html")) or None
    heading_path = [str(b.get("text") or "").strip() for b in headings]
    semantic_text = "\n".join([text] + captions).strip()
    retrieval_parts = [f"教材：{book['title']}"]
    if heading_path:
        retrieval_parts.append("章节：" + " > ".join(heading_path))
    if content_type in VISUAL_TYPES:
        retrieval_parts.append("内容类型：" + {"table": "表格", "image": "图像", "chart": "图表"}[content_type])
    retrieval_parts.append(text)
    retrieval_text = "\n".join(p for p in retrieval_parts if p.strip())
    id_text = "\n".join([text] + captions)
    payload = {"text": text, "html": html, "captions": captions, "image_paths": images,
               "heading_path": heading_path, "content_type": content_type}
    result = {
        "schema_version": "localmm-rag.chunk.v2", "corpus_version": VERSION,
        "chunk_id": f"{book['book_id']}_{segment['segment_id']}_{VERSION}_c{sequence:06d}",
        "book_id": book["book_id"], "book_title": book["title"], "segment_id": segment["segment_id"],
        "content_type": content_type, "heading_path": heading_path,
        "heading_block_ids": [b["block_id"] for b in headings],
        "page_idx_start": min(int(b["page_idx"]) for b in blocks),
        "page_idx_end": max(int(b["page_idx"]) for b in blocks),
        "pdf_page_start": min(int(b["pdf_page"]) for b in blocks),
        "pdf_page_end": max(int(b["pdf_page"]) for b in blocks),
        # No unverified printed-page arithmetic is introduced during chunking.
        "printed_page_start": None, "printed_page_end": None,
        "block_ids": [b["block_id"] for b in blocks], "source_block_count": len(blocks),
        "source_block_types": _unique(b.get("type") or "unknown" for b in blocks),
        "source_blocks": [_source_record(b) for b in blocks],
        "text": text, "retrieval_text": retrieval_text, "semantic_text": semantic_text,
        "text_searchable": bool(semantic_text),
        "retrieval_modes": (["text"] if semantic_text else []) + (["visual"] if images else []),
        "html": html, "captions": captions, "image_paths": images,
        "figure_ids": _unique(s.replace(" ", "") for s in re.findall(r"图\s*\d+(?:[.\-]\d+)+", id_text)),
        "table_ids": _unique(s.replace(" ", "") for s in re.findall(r"表\s*\d+(?:[.\-]\d+)+", id_text)),
        "source_pdf": source["pdf"], "source_markdown": source["markdown"],
        "oversize": len(text) > max_chars,
        "content_sha256": _sha(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")),
    }
    if source.get('locator_kind') == 'rendered_pdf_candidates':
        # The normalized page is a storage/navigation bucket. Keep the full
        # candidate range; never turn its first bucket into an exact citation.
        candidates = sorted({page for block in blocks for page in block['candidate_pdf_pages']})
        result.update(source_kind=source['source_kind'],locator_kind='rendered_pdf_candidates',
            locator_status='candidate_only',candidate_pdf_pages=candidates,
            pdf_page_start=min(candidates),pdf_page_end=max(candidates),
            native_ast_pointers=[block['native_ast_pointer'] for block in blocks])
    return result


def build_chunks(document: dict, target_chars: int = 900, max_chars: int = 1400) -> list[dict]:
    """Group body blocks under headings and keep visual blocks independently."""
    if target_chars <= 0 or max_chars < target_chars:
        raise ValueError("Require 0 < target_chars <= max_chars")
    source = _blocks(document)
    ids = [b["block_id"] for b in source]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate normalized block_id")
    unknown = [b["block_id"] for b in source if _policy(b) == "unknown_nonempty"]
    if unknown:
        raise CorpusPolicyError("Unknown nonempty block types require a policy: " + ", ".join(unknown))
    chunks, buffer = [], []
    heading_levels: dict[int, dict] = {}
    document_heading: dict | None = None

    def headings():
        result = [heading_levels[level] for level in sorted(heading_levels)]
        return ([document_heading] if document_heading else []) + result

    def flush():
        if buffer:
            chunks.append(_make_chunk(document, len(chunks) + 1, list(buffer), headings(), "text", max_chars))
            buffer.clear()

    for block in source:
        policy, kind = _policy(block), block.get("type") or "unknown"
        if policy == "heading_context":
            flush()
            if not str(block.get("text") or "").strip():
                continue
            if kind == "doc_title":
                document_heading = block
                heading_levels.clear()
            else:
                match = re.search(r"\d+", str(block.get("level") or 1))
                level = max(1, min(6, int(match.group()) if match else 1))
                heading_levels = {n: b for n, b in heading_levels.items() if n < level}
                heading_levels[level] = block
        elif policy == "retain_content" and kind in VISUAL_TYPES:
            flush()
            chunks.append(_make_chunk(document, len(chunks) + 1, [block], headings(), kind, max_chars))
        elif policy == "retain_content":
            # Account for separators too, then retain an oversized single block
            # verbatim. A later span-aware splitter can be evaluated separately.
            current = sum(len(str(b.get("text") or "")) for b in buffer) + 2 * max(0, len(buffer) - 1)
            incoming = len(str(block.get("text") or ""))
            if buffer and current + incoming + 2 > max_chars:
                flush()
            buffer.append(block)
            length = sum(len(str(b.get("text") or "")) for b in buffer) + 2 * (len(buffer) - 1)
            if length >= target_chars:
                flush()
        # Decoration/empty policies are emitted to coverage.json, not discarded
        # from accounting merely because they are absent from retrieval chunks.
    flush()
    return chunks


def audit_coverage(document: dict, chunks: list[dict]) -> dict:
    """Audit *all* input blocks against real output, including excluded types.

    This audit does not accept a caller-supplied whitelist/covered-ID set. It
    recomputes source-to-chunk relations and verifies text, HTML, captions, image
    paths, and complete source spans rather than trusting a builder PASS flag.
    """
    source = _blocks(document)
    refs, heading_refs = defaultdict(list), defaultdict(list)
    for chunk in chunks:
        for ident in chunk.get("block_ids", []):
            refs[ident].append(chunk)
        for ident in chunk.get("heading_block_ids", []):
            heading_refs[ident].append(chunk["chunk_id"])
    source_ids = [b["block_id"] for b in source]
    missing, unknown, mismatch, records = [], [], [], []
    for block in source:
        ident, policy = block["block_id"], _policy(block)
        matches = refs.get(ident, [])
        if policy == "retain_content" and not matches:
            missing.append(ident)
        if policy == "unknown_nonempty":
            unknown.append(ident)
        if matches:
            raw_text = str(block.get("text") or "")
            valid = len(matches) == 1
            chunk = matches[0]
            valid = valid and (not raw_text.strip() or raw_text in chunk.get("text", ""))
            valid = valid and (not block.get("html") or block["html"] in (chunk.get("html") or ""))
            valid = valid and set(block.get("image_paths", [])) <= set(chunk.get("image_paths", []))
            valid = valid and set(block.get("captions", [])) <= set(chunk.get("captions", []))
            provenance = [r for r in chunk.get("source_blocks", []) if r.get("block_id") == ident]
            valid = valid and provenance == [_source_record(block)]
            if not valid:
                mismatch.append(ident)
        records.append({"block_id": ident, "type": block.get("type") or "unknown", "policy": policy,
                        "text_characters": len(str(block.get("text") or "")),
                        "chunk_ids": [c["chunk_id"] for c in matches],
                        "heading_context_chunk_ids": heading_refs.get(ident, []),
                        "image_paths": block.get("image_paths", [])})
    duplicate_source = sorted(ident for ident, n in Counter(source_ids).items() if n > 1)
    duplicate_chunks = sorted(ident for ident, n in Counter(c["chunk_id"] for c in chunks).items() if n > 1)
    unexpected = sorted((set(refs) | set(heading_refs)) - set(source_ids))
    # A decoration accidentally indexed as body is also a policy violation.
    improper = [r["block_id"] for r in records if r["chunk_ids"] and r["policy"] != "retain_content"]
    passed = not any([missing, unknown, mismatch, duplicate_source, duplicate_chunks, unexpected, improper])
    return {"schema_version": "localmm-rag.coverage.v2", "passed": passed,
            "input_block_count": len(source), "accounted_input_block_count": len(records),
            "input_type_counts": dict(Counter(r["type"] for r in records)),
            "policy_counts": dict(Counter(r["policy"] for r in records)),
            "retained_content_block_count": sum(bool(r["chunk_ids"]) for r in records),
            "retained_content_characters": sum(r["text_characters"] for r in records if r["chunk_ids"]),
            "missing_content_block_ids": missing, "unknown_nonempty_block_ids": unknown,
            "payload_mismatch_block_ids": mismatch, "duplicate_source_block_ids": duplicate_source,
            "duplicate_chunk_ids": duplicate_chunks, "unexpected_source_block_ids": unexpected,
            "improperly_retained_block_ids": improper,
            "heading_blocks_without_chunk_context": [r["block_id"] for r in records
                                                      if r["policy"] == "heading_context" and not r["heading_context_chunk_ids"]],
            "oversize_chunks": [{"chunk_id": c["chunk_id"], "text_characters": len(c["text"]),
                                  "block_ids": c["block_ids"]} for c in chunks if c.get("oversize")],
            "blocks": records}


def map_benchmark(benchmark: dict, old_chunks: list[dict], new_chunks: list[dict]) -> tuple[dict, dict]:
    """Rebind frozen gold via source blocks; mark split evidence for review."""
    number_lookup, old_lookup = {}, {}
    for old in old_chunks:
        ident = old["chunk_id"]
        if ident in old_lookup:
            raise ValueError("Duplicate old chunk_id: " + ident)
        old_lookup[ident] = old
        match = re.search(r"_c(\d+)$", ident)
        if match:
            number = int(match.group(1))
            if number in number_lookup:
                raise ValueError("Ambiguous old chunk number: " + str(number))
            number_lookup[number] = ident
    source_to_new = defaultdict(list)
    for chunk in new_chunks:
        for ident in chunk["block_ids"]:
            source_to_new[ident].append(chunk["chunk_id"])
    rebound = copy.deepcopy(benchmark)
    rebound["benchmark_id"] = str(benchmark.get("benchmark_id", "benchmark")) + "_full_v2_lineage"
    rebound["corpus_version"] = VERSION
    rebound["gold_status"] = "source_block_lineage_only_requires_semantic_review"
    rebound["metric_interpretation"] = "Any mapped chunk hit is lineage compatibility, not proof of all answer facets."
    all_groups = {}
    for question in rebound.get("questions", []):
        numbers = question.pop("relevant_chunk_numbers", [])
        old_ids = question.get("relevant_chunk_ids", []) or [number_lookup.get(int(n)) for n in numbers]
        if not old_ids or any(ident not in old_lookup for ident in old_ids):
            raise ValueError("Unresolved old gold for question: " + str(question.get("id")))
        groups = []
        for old_id in old_ids:
            block_ids = old_lookup[old_id].get("block_ids", [])
            if not block_ids:
                raise ValueError("Old gold has no source blocks: " + old_id)
            absent = [ident for ident in block_ids if not source_to_new.get(ident)]
            if absent:
                raise ValueError("Old gold source blocks missing in v2: " + ", ".join(absent))
            mapped = _unique(cid for chunk in new_chunks if set(chunk["block_ids"]) & set(block_ids)
                             for cid in [chunk["chunk_id"]])
            group = {"old_chunk_id": old_id, "source_block_ids": list(block_ids), "mapped_chunk_ids": mapped,
                     "requires_multi_chunk_review": len(mapped) > 1,
                     "matched_source_blocks": {cid: [ident for ident in block_ids if cid in source_to_new[ident]] for cid in mapped}}
            groups.append(group)
            all_groups[old_id] = group
        question["original_relevant_chunk_numbers"] = numbers
        question["original_relevant_chunk_ids"] = list(old_ids)
        question["relevant_chunk_ids"] = _unique(cid for g in groups for cid in g["mapped_chunk_ids"])
        question["gold_mapping_groups"] = groups
        question["requires_multi_chunk_review"] = any(g["requires_multi_chunk_review"] for g in groups)
    return rebound, {"schema_version": "localmm-rag.gold-lineage.v1", "gold_status": rebound["gold_status"],
                     "question_count": len(rebound.get("questions", [])), "old_chunk_mappings": list(all_groups.values())}


def _fingerprint(path: Path, base: Path | None = None) -> dict:
    label = path.relative_to(base).as_posix() if base and path.is_relative_to(base) else path.name
    return {"path": label, "sha256": _sha(path.read_bytes()), "bytes": path.stat().st_size}


def build_corpus(book_root: Path, output_dir: Path | None = None, benchmark_path: Path | None = None,
                 target_chars: int = 900, max_chars: int = 1400) -> dict:
    """Validate everything before creating a fresh, versioned output directory."""
    book_root = Path(book_root).resolve()
    output_dir = Path(output_dir).resolve() if output_dir else book_root / "corpus/versions" / VERSION
    # Path.resolve also catches symlinks pointing into protected original data.
    protected = [book_root / name for name in ("normalized", "parsed", "source")]
    if output_dir == book_root / "corpus" or book_root.is_relative_to(output_dir) or any(output_dir.is_relative_to(p) for p in protected):
        raise ValueError("Output must not overwrite the book root, original corpus, or source/parsed/normalized paths")
    if output_dir.exists():
        raise FileExistsError("Refusing to overwrite existing output: " + str(output_dir))
    normalized = book_root / "normalized/document.json"
    document = _read(normalized)
    chunks = build_chunks(document, target_chars, max_chars)
    coverage = audit_coverage(document, chunks)
    if not coverage["passed"]:
        raise ValueError("Coverage audit failed: " + json.dumps({k: v for k, v in coverage.items() if k != "blocks"}))
    inputs = {"normalized": _fingerprint(normalized, book_root)}
    artifacts = {"chunks.jsonl": b"".join((json.dumps(c, ensure_ascii=False) + "\n").encode("utf-8") for c in chunks),
                 "coverage.json": _json_bytes(coverage)}
    if benchmark_path:
        benchmark_path = Path(benchmark_path).resolve()
        old_path = book_root / "corpus/chunks.jsonl"
        old_chunks = [json.loads(line) for line in old_path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        rebound, lineage = map_benchmark(_read(benchmark_path), old_chunks, chunks)
        artifacts["benchmark_v2_lineage.json"] = _json_bytes(rebound)
        artifacts["original_gold_mapping.json"] = _json_bytes(lineage)
        inputs["frozen_benchmark"] = _fingerprint(benchmark_path)
        inputs["frozen_v1_chunks"] = _fingerprint(old_path, book_root)
    manifest = {
        "schema_version": "localmm-rag.corpus-manifest.v2", "corpus_version": VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(), "book_id": document["book"]["book_id"],
        "chunk_count": len(chunks), "chunk_types": dict(Counter(c["content_type"] for c in chunks)),
        "text_searchable_chunk_count": sum(c["text_searchable"] for c in chunks),
        "coverage_passed": coverage["passed"], "oversize_chunk_count": len(coverage["oversize_chunks"]),
        "chunking": {"target_chars": target_chars, "max_chars": max_chars,
                     "oversize_strategy": "retain_whole_source_block_and_report",
                     "body_types": sorted(BODY_TYPES), "visual_types": sorted(VISUAL_TYPES),
                     "heading_types": sorted(HEADING_TYPES), "excluded_decoration_types": sorted(DECORATION_TYPES)},
        "inputs": inputs, "code": _fingerprint(Path(__file__)),
        "outputs": {name: {"sha256": _sha(data), "bytes": len(data)} for name, data in artifacts.items()},
        "reproducible_command": {"module": "localmm_rag.corpus_v2", "arguments": {
            "--book-root": "BOOK_ROOT", "--output-dir": "NEW_OUTPUT_DIRECTORY",
            "--benchmark": "FROZEN_BENCHMARK_PATH" if benchmark_path else None,
            "--target-chars": target_chars, "--max-chars": max_chars}},
        "limitations": ["No source OCR correction or vision interpretation is performed.",
                        "Oversized blocks require an explicit later embedding length policy.",
                        "Gold rebinding is source lineage; semantic adequacy and split evidence require review.",
                        "Titles without following body context are reported; decoration is preserved in the input, not indexed."],
    }
    output_dir.mkdir(parents=True, exist_ok=False)
    for name, data in artifacts.items():
        (output_dir / name).write_bytes(data)
    (output_dir / "manifest.json").write_bytes(_json_bytes(manifest))
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--book-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--benchmark", type=Path)
    parser.add_argument("--target-chars", type=int, default=900)
    parser.add_argument("--max-chars", type=int, default=1400)
    args = parser.parse_args(argv)
    try:
        manifest = build_corpus(args.book_root, args.output_dir, args.benchmark, args.target_chars, args.max_chars)
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f"Corpus v2 failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps({k: manifest[k] for k in ("corpus_version", "chunk_count", "chunk_types", "coverage_passed", "oversize_chunk_count")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
