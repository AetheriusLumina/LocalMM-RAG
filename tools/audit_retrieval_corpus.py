from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


RELEVANT_SOURCE_TYPES = {
    "text",
    "table",
    "image",
}

REQUIRED_FIELDS = {
    "schema_version",
    "chunk_id",
    "book_id",
    "book_title",
    "segment_id",
    "content_type",
    "heading_path",
    "page_idx_start",
    "page_idx_end",
    "pdf_page_start",
    "pdf_page_end",
    "block_ids",
    "source_block_count",
    "text",
    "retrieval_text",
    "semantic_text",
    "text_searchable",
    "retrieval_modes",
    "html",
    "captions",
    "image_paths",
    "figure_ids",
    "table_ids",
    "source_pdf",
    "source_markdown",
    "content_sha256",
}


def load_json(path: Path) -> Any:
    return json.loads(
        path.read_text(
            encoding="utf-8-sig",
            errors="strict",
        )
    )


def load_jsonl(path: Path) -> list[dict]:

    result = []

    with path.open(
        "r",
        encoding="utf-8-sig",
    ) as f:

        for line_no, line in enumerate(
            f,
            start=1,
        ):

            line = line.strip()

            if not line:
                continue

            try:
                item = json.loads(
                    line
                )

            except Exception as exc:
                raise RuntimeError(
                    f"chunks.jsonl 第{line_no}行 "
                    f"JSON错误：{exc}"
                )

            if not isinstance(
                item,
                dict,
            ):
                raise RuntimeError(
                    f"chunks.jsonl 第{line_no}行 "
                    "不是JSON对象"
                )

            result.append(
                item
            )

    return result


def compact(
    value: Any,
    limit: int = 220,
) -> str:

    text = str(
        value or ""
    ).replace(
        "\n",
        " ",
    ).strip()

    if len(text) > limit:
        return (
            text[:limit]
            + "..."
        )

    return text


def main():

    parser = argparse.ArgumentParser(
        description=(
            "Audit LocalMM-RAG retrieval corpus"
        )
    )

    parser.add_argument(
        "--book-root",
        required=True,
    )

    args = parser.parse_args()

    book_root = Path(
        args.book_root
    ).resolve()

    document_path = (
        book_root
        / "normalized"
        / "document.json"
    )

    chunks_path = (
        book_root
        / "corpus"
        / "chunks.jsonl"
    )

    parsed_root = (
        book_root
        / "parsed"
        / "mineru4_unpacked"
    )

    report_path = (
        book_root
        / "corpus"
        / "quality_audit.txt"
    )

    for path in [
        document_path,
        chunks_path,
    ]:

        if not path.is_file():
            raise SystemExit(
                f"缺少文件：{path}"
            )

    if not parsed_root.is_dir():
        raise SystemExit(
            f"缺少 parsed root：{parsed_root}"
        )

    document = load_json(
        document_path
    )

    chunks = load_jsonl(
        chunks_path
    )

    pages = (
        document.get("pages")
        or []
    )

    page_count = len(
        pages
    )

    # --------------------------------------------------
    # Source block index
    # --------------------------------------------------

    source_blocks = {}

    relevant_source_blocks = {}

    for page in pages:

        for block in (
            page.get("blocks")
            or []
        ):

            block_id = block.get(
                "block_id"
            )

            if not block_id:
                continue

            if block_id in source_blocks:
                raise RuntimeError(
                    "Normalized document存在重复block_id："
                    f"{block_id}"
                )

            source_blocks[
                block_id
            ] = block

            if (
                block.get("type")
                in RELEVANT_SOURCE_TYPES
            ):

                relevant_source_blocks[
                    block_id
                ] = block

    print(
        "===== LocalMM-RAG Corpus Quality Audit ====="
    )
    print()

    print(
        "Book root        :",
        book_root,
    )

    print(
        "Pages            :",
        page_count,
    )

    print(
        "Source blocks    :",
        len(source_blocks),
    )

    print(
        "Relevant blocks  :",
        len(
            relevant_source_blocks
        ),
    )

    print(
        "Chunks           :",
        len(chunks),
    )

    print()

    type_counts = Counter(
        chunk.get(
            "content_type"
        )
        for chunk in chunks
    )

    # --------------------------------------------------
    # Basic schema
    # --------------------------------------------------

    missing_fields = []

    duplicate_chunk_ids = []

    seen_chunk_ids = set()

    base64_chunks = []

    invalid_pages = []

    source_count_mismatches = []

    bad_heading_paths = []

    for chunk in chunks:

        chunk_id = chunk.get(
            "chunk_id"
        )

        missing = (
            REQUIRED_FIELDS
            - set(
                chunk.keys()
            )
        )

        if missing:
            missing_fields.append(
                (
                    chunk_id,
                    sorted(
                        missing
                    ),
                )
            )

        if chunk_id in seen_chunk_ids:
            duplicate_chunk_ids.append(
                chunk_id
            )

        seen_chunk_ids.add(
            chunk_id
        )

        serialized = json.dumps(
            chunk,
            ensure_ascii=False,
        ).lower()

        if (
            "data:image/" in serialized
            or ";base64," in serialized
        ):

            base64_chunks.append(
                chunk_id
            )

        p0 = chunk.get(
            "page_idx_start"
        )

        p1 = chunk.get(
            "page_idx_end"
        )

        pdf0 = chunk.get(
            "pdf_page_start"
        )

        pdf1 = chunk.get(
            "pdf_page_end"
        )

        valid_pages = (
            isinstance(p0, int)
            and isinstance(p1, int)
            and isinstance(pdf0, int)
            and isinstance(pdf1, int)
            and 0 <= p0 <= p1 < page_count
            and 1 <= pdf0 <= pdf1 <= page_count
            and pdf0 == p0 + 1
            and pdf1 == p1 + 1
        )

        if not valid_pages:
            invalid_pages.append(
                chunk_id
            )

        block_ids = (
            chunk.get("block_ids")
            or []
        )

        if (
            chunk.get(
                "source_block_count"
            )
            != len(block_ids)
        ):

            source_count_mismatches.append(
                chunk_id
            )

        if not isinstance(
            chunk.get(
                "heading_path"
            ),
            list,
        ):

            bad_heading_paths.append(
                chunk_id
            )

    # --------------------------------------------------
    # Source block ownership
    # --------------------------------------------------

    block_to_chunks = defaultdict(
        list
    )

    unknown_block_ids = []

    nonrelevant_block_ids = []

    chunk_page_vs_source = []

    for chunk in chunks:

        chunk_id = chunk.get(
            "chunk_id"
        )

        block_ids = (
            chunk.get("block_ids")
            or []
        )

        source_page_idxs = []

        for block_id in block_ids:

            block_to_chunks[
                block_id
            ].append(
                chunk_id
            )

            block = source_blocks.get(
                block_id
            )

            if block is None:

                unknown_block_ids.append(
                    (
                        chunk_id,
                        block_id,
                    )
                )

                continue

            if (
                block_id
                not in relevant_source_blocks
            ):

                nonrelevant_block_ids.append(
                    (
                        chunk_id,
                        block_id,
                    )
                )

            source_page_idxs.append(
                block.get(
                    "page_idx"
                )
            )

        source_page_idxs = [
            x
            for x in source_page_idxs
            if isinstance(
                x,
                int,
            )
        ]

        if source_page_idxs:

            expected_start = min(
                source_page_idxs
            )

            expected_end = max(
                source_page_idxs
            )

            if (
                chunk.get(
                    "page_idx_start"
                )
                != expected_start
                or chunk.get(
                    "page_idx_end"
                )
                != expected_end
            ):

                chunk_page_vs_source.append(
                    {
                        "chunk_id":
                            chunk_id,

                        "chunk_range":
                            (
                                chunk.get(
                                    "page_idx_start"
                                ),
                                chunk.get(
                                    "page_idx_end"
                                ),
                            ),

                        "source_range":
                            (
                                expected_start,
                                expected_end,
                            ),
                    }
                )

    duplicate_block_assignment = {
        block_id:
            owners
        for block_id, owners
        in block_to_chunks.items()
        if len(owners) > 1
    }

    covered_relevant = {
        block_id
        for block_id
        in block_to_chunks
        if block_id
        in relevant_source_blocks
    }

    missing_source_blocks = sorted(
        set(
            relevant_source_blocks
        )
        - covered_relevant
    )

    # --------------------------------------------------
    # Images
    # --------------------------------------------------

    image_ref_count = 0

    unique_image_refs = set()

    missing_images = []

    for chunk in chunks:

        for rel in (
            chunk.get(
                "image_paths"
            )
            or []
        ):

            image_ref_count += 1

            rel = (
                str(rel)
                .replace("\\", "/")
                .lstrip("./")
            )

            unique_image_refs.add(
                rel
            )

            path = (
                parsed_root
                / Path(rel)
            )

            if not path.is_file():

                missing_images.append(
                    (
                        chunk.get(
                            "chunk_id"
                        ),
                        rel,
                    )
                )

    # --------------------------------------------------
    # Chunk type quality
    # --------------------------------------------------

    bad_image_chunks = []

    visual_only_image_chunks = []

    bad_table_chunks = []

    bad_text_chunks = []

    bad_search_flags = []

    empty_text_chunks = []

    cross_page_text_chunks = []

    for chunk in chunks:

        chunk_id = chunk.get(
            "chunk_id"
        )

        content_type = chunk.get(
            "content_type"
        )

        block_ids = (
            chunk.get(
                "block_ids"
            )
            or []
        )

        image_paths = (
            chunk.get(
                "image_paths"
            )
            or []
        )

        modes = (
            chunk.get(
                "retrieval_modes"
            )
            or []
        )

        text_searchable = bool(
            chunk.get(
                "text_searchable"
            )
        )

        semantic = str(
            chunk.get(
                "semantic_text"
            )
            or ""
        ).strip()

        raw_text = str(
            chunk.get(
                "text"
            )
            or ""
        ).strip()

        html = str(
            chunk.get(
                "html"
            )
            or ""
        ).strip()

        if text_searchable:

            if "text" not in modes:
                bad_search_flags.append(
                    (
                        chunk_id,
                        "text_searchable_without_text_mode",
                    )
                )

        else:

            if "text" in modes:
                bad_search_flags.append(
                    (
                        chunk_id,
                        "text_mode_when_not_searchable",
                    )
                )

        if image_paths:

            if "visual" not in modes:
                bad_search_flags.append(
                    (
                        chunk_id,
                        "images_without_visual_mode",
                    )
                )

        else:

            if "visual" in modes:
                bad_search_flags.append(
                    (
                        chunk_id,
                        "visual_mode_without_images",
                    )
                )

        if content_type == "image":

            if (
                len(block_ids) != 1
                or not image_paths
                or "visual" not in modes
            ):

                bad_image_chunks.append(
                    chunk_id
                )

            if not semantic:

                visual_only_image_chunks.append(
                    chunk_id
                )

                if text_searchable:

                    bad_search_flags.append(
                        (
                            chunk_id,
                            "visual_only_marked_text_searchable",
                        )
                    )

        elif content_type == "table":

            if (
                len(block_ids) != 1
                or not (
                    semantic
                    or raw_text
                    or html
                    or image_paths
                )
            ):

                bad_table_chunks.append(
                    chunk_id
                )

        elif content_type == "text":

            if not block_ids:

                bad_text_chunks.append(
                    chunk_id
                )

            if not (
                semantic
                or raw_text
            ):

                empty_text_chunks.append(
                    chunk_id
                )

            if (
                chunk.get(
                    "page_idx_start"
                )
                != chunk.get(
                    "page_idx_end"
                )
            ):

                cross_page_text_chunks.append(
                    chunk_id
                )

        else:

            bad_text_chunks.append(
                chunk_id
            )

    # --------------------------------------------------
    # Duplicate hashes
    # --------------------------------------------------

    hash_groups = defaultdict(
        list
    )

    for chunk in chunks:

        digest = chunk.get(
            "content_sha256"
        )

        if digest:

            hash_groups[
                digest
            ].append(
                chunk
            )

    duplicate_hash_groups = {
        digest:
            group
        for digest, group
        in hash_groups.items()
        if len(group) > 1
    }

    # --------------------------------------------------
    # Batch boundary crossing
    # Informational only.
    # --------------------------------------------------

    batch_manifest_path = (
        book_root
        / "ingestion"
        / "batched_manifest.json"
    )

    boundary_pages = set()

    if batch_manifest_path.is_file():

        batch_manifest = load_json(
            batch_manifest_path
        )

        for batch in (
            batch_manifest.get(
                "batches"
            )
            or []
        )[:-1]:

            boundary_pages.add(
                batch[
                    "core_end"
                ]
            )

    cross_boundary_text_chunks = []

    for chunk in chunks:

        if (
            chunk.get(
                "content_type"
            )
            != "text"
        ):
            continue

        pdf_start = chunk.get(
            "pdf_page_start"
        )

        pdf_end = chunk.get(
            "pdf_page_end"
        )

        if not (
            isinstance(
                pdf_start,
                int,
            )
            and isinstance(
                pdf_end,
                int,
            )
        ):
            continue

        for boundary in (
            boundary_pages
        ):

            if (
                pdf_start
                <= boundary
                < pdf_end
            ):

                cross_boundary_text_chunks.append(
                    (
                        chunk.get(
                            "chunk_id"
                        ),
                        boundary,
                        pdf_start,
                        pdf_end,
                    )
                )

    # --------------------------------------------------
    # Sensitive PDF page 265
    # --------------------------------------------------

    sensitive_chunks = [
        chunk
        for chunk in chunks
        if (
            isinstance(
                chunk.get(
                    "pdf_page_start"
                ),
                int,
            )
            and isinstance(
                chunk.get(
                    "pdf_page_end"
                ),
                int,
            )
            and chunk[
                "pdf_page_start"
            ]
            <= 265
            <= chunk[
                "pdf_page_end"
            ]
        )
    ]

    # --------------------------------------------------
    # Hard failure conditions
    # --------------------------------------------------

    hard_failures = {
        "missing_fields":
            len(missing_fields),

        "duplicate_chunk_ids":
            len(
                duplicate_chunk_ids
            ),

        "base64_contaminated":
            len(base64_chunks),

        "invalid_page_ranges":
            len(invalid_pages),

        "source_count_mismatch":
            len(
                source_count_mismatches
            ),

        "bad_heading_paths":
            len(
                bad_heading_paths
            ),

        "unknown_block_ids":
            len(
                unknown_block_ids
            ),

        "nonrelevant_block_ids":
            len(
                nonrelevant_block_ids
            ),

        "duplicate_block_assignment":
            len(
                duplicate_block_assignment
            ),

        "missing_source_blocks":
            len(
                missing_source_blocks
            ),

        "chunk_page_vs_source":
            len(
                chunk_page_vs_source
            ),

        "missing_image_files":
            len(
                missing_images
            ),

        "bad_image_chunks":
            len(
                bad_image_chunks
            ),

        "bad_table_chunks":
            len(
                bad_table_chunks
            ),

        "bad_text_chunks":
            len(
                bad_text_chunks
            ),

        "bad_search_flags":
            len(
                bad_search_flags
            ),

        "empty_text_chunks":
            len(
                empty_text_chunks
            ),
    }

    hard_pass = not any(
        hard_failures.values()
    )

    # --------------------------------------------------
    # Report
    # --------------------------------------------------

    lines = [
        "LocalMM-RAG Retrieval Corpus Quality Audit",
        "=" * 86,
        "",
        f"book_root: {book_root}",
        f"pages: {page_count}",
        f"source_blocks: {len(source_blocks)}",
        (
            "relevant_source_blocks: "
            f"{len(relevant_source_blocks)}"
        ),
        (
            "covered_relevant_blocks: "
            f"{len(covered_relevant)}"
        ),
        f"chunks: {len(chunks)}",
        f"chunk_types: {dict(type_counts)}",
        (
            "image_refs: "
            f"{image_ref_count}"
        ),
        (
            "unique_image_refs: "
            f"{len(unique_image_refs)}"
        ),
        "",
        "HARD CHECKS",
        "-" * 86,
    ]

    for name, value in (
        hard_failures.items()
    ):

        lines.append(
            f"{name}: {value}"
        )

    lines.extend(
        [
            "",
            "INFORMATIONAL",
            "-" * 86,
            (
                "visual_only_image_chunks: "
                f"{len(visual_only_image_chunks)}"
            ),
            (
                "cross_page_text_chunks: "
                f"{len(cross_page_text_chunks)}"
            ),
            (
                "cross_boundary_text_chunks: "
                f"{len(cross_boundary_text_chunks)}"
            ),
            (
                "duplicate_hash_groups: "
                f"{len(duplicate_hash_groups)}"
            ),
            "",
            "DUPLICATE HASH GROUPS",
            "-" * 86,
        ]
    )

    for digest, group in (
        duplicate_hash_groups.items()
    ):

        lines.append(
            f"HASH {digest}"
        )

        for chunk in group:

            lines.append(
                (
                    "  "
                    f"{chunk.get('chunk_id')} "
                    f"type={chunk.get('content_type')} "
                    f"pdf="
                    f"{chunk.get('pdf_page_start')}-"
                    f"{chunk.get('pdf_page_end')} "
                    f"text={compact(chunk.get('semantic_text') or chunk.get('text'))}"
                )
            )

    lines.extend(
        [
            "",
            "CROSS-BATCH TEXT CHUNKS",
            "-" * 86,
        ]
    )

    for item in (
        cross_boundary_text_chunks
    ):

        lines.append(
            (
                f"{item[0]} | "
                f"boundary={item[1]} | "
                f"pdf={item[2]}-{item[3]}"
            )
        )

    lines.extend(
        [
            "",
            "SENSITIVE PDF PAGE 265",
            "-" * 86,
            (
                "chunks_covering_page_265: "
                f"{len(sensitive_chunks)}"
            ),
        ]
    )

    for chunk in sensitive_chunks:

        lines.extend(
            [
                (
                    f"{chunk.get('chunk_id')} | "
                    f"type={chunk.get('content_type')} | "
                    f"pdf="
                    f"{chunk.get('pdf_page_start')}-"
                    f"{chunk.get('pdf_page_end')} | "
                    f"blocks={len(chunk.get('block_ids') or [])} | "
                    f"images={len(chunk.get('image_paths') or [])} | "
                    f"modes={chunk.get('retrieval_modes')}"
                ),
                (
                    "  text: "
                    + compact(
                        chunk.get(
                            "semantic_text"
                        )
                        or chunk.get(
                            "text"
                        ),
                        900,
                    )
                ),
            ]
        )

    lines.extend(
        [
            "",
            "=" * 86,
            (
                "RESULT: PASS — "
                "Corpus Quality Audit"
                if hard_pass
                else
                "RESULT: FAIL — "
                "Corpus Quality Audit"
            ),
        ]
    )

    report_path.write_text(
        "\n".join(lines),
        encoding="utf-8-sig",
    )

    print(
        "===== Corpus Quality Audit ====="
    )
    print()

    print(
        "Chunks                    :",
        len(chunks),
    )

    print(
        "Types                     :",
        dict(type_counts),
    )

    print(
        "Relevant source blocks    :",
        len(
            relevant_source_blocks
        ),
    )

    print(
        "Covered source blocks     :",
        len(
            covered_relevant
        ),
    )

    print(
        "Missing source blocks     :",
        len(
            missing_source_blocks
        ),
    )

    print(
        "Missing fields            :",
        len(
            missing_fields
        ),
    )

    print(
        "Duplicate chunk IDs       :",
        len(
            duplicate_chunk_ids
        ),
    )

    print(
        "Base64 contaminated       :",
        len(
            base64_chunks
        ),
    )

    print(
        "Invalid page ranges       :",
        len(
            invalid_pages
        ),
    )

    print(
        "Duplicate block assignment:",
        len(
            duplicate_block_assignment
        ),
    )

    print(
        "Chunk/source page mismatch:",
        len(
            chunk_page_vs_source
        ),
    )

    print(
        "Missing image files       :",
        len(
            missing_images
        ),
    )

    print(
        "Bad image chunks          :",
        len(
            bad_image_chunks
        ),
    )

    print(
        "Visual-only image chunks  :",
        len(
            visual_only_image_chunks
        ),
    )

    print(
        "Bad table chunks          :",
        len(
            bad_table_chunks
        ),
    )

    print(
        "Bad text chunks           :",
        len(
            bad_text_chunks
        ),
    )

    print(
        "Bad search flags          :",
        len(
            bad_search_flags
        ),
    )

    print(
        "Empty text chunks         :",
        len(
            empty_text_chunks
        ),
    )

    print(
        "Cross-page text chunks    :",
        len(
            cross_page_text_chunks
        ),
    )

    print(
        "Cross-batch text chunks   :",
        len(
            cross_boundary_text_chunks
        ),
    )

    print(
        "Duplicate hash groups     :",
        len(
            duplicate_hash_groups
        ),
        "(informational)",
    )

    print()
    print(
        "===== Sensitive PDF Page 265 ====="
    )

    print(
        "Chunks covering page 265  :",
        len(
            sensitive_chunks
        ),
    )

    for chunk in sensitive_chunks:

        print(
            " ",
            chunk.get(
                "chunk_id"
            ),
            "|",
            chunk.get(
                "content_type"
            ),
            "| images =",
            len(
                chunk.get(
                    "image_paths"
                )
                or []
            ),
            "| modes =",
            chunk.get(
                "retrieval_modes"
            ),
        )

        print(
            "   ",
            compact(
                chunk.get(
                    "semantic_text"
                )
                or chunk.get(
                    "text"
                ),
                500,
            ),
        )

    print()
    print(
        "Report:"
    )

    print(
        report_path
    )

    print()

    if hard_pass:

        print(
            "RESULT: PASS — "
            "Corpus Quality Audit"
        )

    else:

        print(
            "RESULT: FAIL — "
            "Corpus Quality Audit"
        )

    # Preserve the full report while making its hard gate visible to callers.
    return 0 if hard_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
