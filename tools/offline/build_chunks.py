from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_TARGET_CHARS = 900
DEFAULT_MAX_CHARS = 1400


FIGURE_RE = re.compile(
    r"图\s*\d+(?:[.\-]\d+)+"
)

TABLE_RE = re.compile(
    r"表\s*\d+(?:[.\-]\d+)+"
)


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def load_json(path: Path) -> Any:
    return json.loads(
        path.read_text(
            encoding="utf-8-sig",
            errors="strict",
        )
    )


def sha256_text(text: str) -> str:
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


def unique(items):
    result = []

    for item in items:
        if item not in result:
            result.append(item)

    return result


def normalize_heading_level(
    value: Any,
) -> int:

    if isinstance(value, int):
        return max(1, min(value, 6))

    if isinstance(value, float):
        return max(
            1,
            min(int(value), 6),
        )

    if isinstance(value, str):

        match = re.search(
            r"\d+",
            value,
        )

        if match:
            return max(
                1,
                min(
                    int(match.group()),
                    6,
                ),
            )

    return 1


def update_heading_stack(
    stack: list[str],
    level: int,
    title: str,
) -> list[str]:

    title = title.strip()

    if not title:
        return stack

    while len(stack) < level:
        stack.append("")

    stack = stack[:level]

    stack[level - 1] = title

    return [
        x
        for x in stack
        if x
    ]


def detect_ids(
    text: str,
) -> tuple[list[str], list[str]]:

    figures = unique(
        x.replace(" ", "")
        for x in FIGURE_RE.findall(text)
    )

    tables = unique(
        x.replace(" ", "")
        for x in TABLE_RE.findall(text)
    )

    return figures, tables


def build_retrieval_text(
    title: str,
    heading_path: list[str],
    content_type: str,
    text: str,
) -> str:

    parts = [
        f"教材：{title}"
    ]

    if heading_path:
        parts.append(
            "章节："
            + " > ".join(
                heading_path
            )
        )

    if content_type == "table":
        parts.append("内容类型：表格")

    elif content_type == "image":
        parts.append("内容类型：图像")

    parts.append(text)

    return "\n".join(
        x
        for x in parts
        if x.strip()
    ).strip()


def make_chunk(
    *,
    sequence: int,
    book_id: str,
    title: str,
    segment_id: str,
    content_type: str,
    heading_path: list[str],
    blocks: list[dict],
    source_pdf: str,
    source_markdown: str,
) -> dict:

    texts = [
        str(block.get("text") or "").strip()
        for block in blocks
        if str(
            block.get("text") or ""
        ).strip()
    ]

    text = "\n\n".join(
        texts
    ).strip()

    image_paths = unique(
        image
        for block in blocks
        for image in (
            block.get("image_paths")
            or []
        )
    )

    block_ids = [
        block["block_id"]
        for block in blocks
    ]

    pages = [
        int(block["pdf_page"])
        for block in blocks
    ]

    page_indices = [
        int(block["page_idx"])
        for block in blocks
    ]

    captions = unique(
        caption
        for block in blocks
        for caption in (
            block.get("captions")
            or []
        )
    )

    html_values = [
        block.get("html")
        for block in blocks
        if block.get("html")
    ]

    html = (
        "\n".join(
            html_values
        )
        if html_values
        else None
    )

    figure_ids, table_ids = (
        detect_ids(
            "\n".join(
                [text]
                + captions
            )
        )
    )

    semantic_text = "\n".join(
        [text] + captions
    ).strip()

    # 纯视觉元素（例如图例符号）不能因为具有教材名/
    # 章节名就自动进入文本向量索引，否则会产生大量
    # 几乎相同的 Dense Embedding。
    text_searchable = bool(
        semantic_text
    )

    retrieval_modes = []

    if text_searchable:
        retrieval_modes.append(
            "text"
        )

    if image_paths:
        retrieval_modes.append(
            "visual"
        )

    retrieval_text = (
        build_retrieval_text(
            title,
            heading_path,
            content_type,
            text,
        )
    )

    chunk_id = (
        f"{book_id}"
        f"_{segment_id}"
        f"_c{sequence:06d}"
    )

    return {
        "schema_version":
            "localmm-rag.chunk.v1",

        "chunk_id":
            chunk_id,

        "book_id":
            book_id,

        "book_title":
            title,

        "segment_id":
            segment_id,

        "content_type":
            content_type,

        "heading_path":
            list(heading_path),

        "page_idx_start":
            min(page_indices),

        "page_idx_end":
            max(page_indices),

        "pdf_page_start":
            min(pages),

        "pdf_page_end":
            max(pages),

        "printed_page_start":
            None,

        "printed_page_end":
            None,

        "block_ids":
            block_ids,

        "source_block_count":
            len(block_ids),

        "text":
            text,

        "retrieval_text":
            retrieval_text,

        "semantic_text":
            semantic_text,

        "text_searchable":
            text_searchable,

        "retrieval_modes":
            retrieval_modes,

        "html":
            html,

        "captions":
            captions,

        "image_paths":
            image_paths,

        "figure_ids":
            figure_ids,

        "table_ids":
            table_ids,

        "source_pdf":
            source_pdf,

        "source_markdown":
            source_markdown,

        "content_sha256":
            sha256_text(
                content_type
                + "\n"
                + retrieval_text
                + "\n"
                + "\n".join(
                    image_paths
                )
            ),
    }


def main():

    parser = argparse.ArgumentParser(
        description=(
            "Build LocalMM-RAG retrieval chunks "
            "from normalized document"
        )
    )

    parser.add_argument(
        "--book-root",
        required=True,
    )

    parser.add_argument(
        "--target-chars",
        type=int,
        default=DEFAULT_TARGET_CHARS,
    )

    parser.add_argument(
        "--max-chars",
        type=int,
        default=DEFAULT_MAX_CHARS,
    )

    args = parser.parse_args()

    if args.target_chars <= 0:
        raise SystemExit(
            "target-chars 必须 > 0"
        )

    if args.max_chars < args.target_chars:
        raise SystemExit(
            "max-chars 必须 >= target-chars"
        )

    book_root = Path(
        args.book_root
    ).resolve()

    normalized_path = (
        book_root
        / "normalized"
        / "document.json"
    )

    corpus_root = (
        book_root
        / "corpus"
    )

    chunks_path = (
        corpus_root
        / "chunks.jsonl"
    )

    summary_path = (
        corpus_root
        / "chunks_summary.json"
    )

    report_path = (
        corpus_root
        / "chunks_report.txt"
    )

    if not normalized_path.is_file():
        raise SystemExit(
            "找不到 normalized/document.json：\n"
            f"{normalized_path}"
        )

    if chunks_path.exists():
        raise SystemExit(
            "chunks.jsonl 已存在，"
            "为避免覆盖而停止：\n"
            f"{chunks_path}"
        )

    document = load_json(
        normalized_path
    )

    book = document["book"]
    segment = document["segment"]
    source = document["source"]

    book_id = book["book_id"]
    title = book["title"]
    segment_id = segment["segment_id"]

    pages = document.get(
        "pages"
    ) or []

    heading_stack: list[str] = []

    chunks: list[dict] = []

    text_buffer: list[dict] = []
    text_buffer_heading: list[str] = []

    covered_source_blocks = set()

    relevant_source_blocks = set()

    sequence = 0


    def flush_text():

        nonlocal sequence
        nonlocal text_buffer
        nonlocal text_buffer_heading

        if not text_buffer:
            return

        sequence += 1

        chunk = make_chunk(
            sequence=sequence,
            book_id=book_id,
            title=title,
            segment_id=segment_id,
            content_type="text",
            heading_path=
                text_buffer_heading,
            blocks=text_buffer,
            source_pdf=
                source["pdf"],
            source_markdown=
                source["markdown"],
        )

        chunks.append(
            chunk
        )

        covered_source_blocks.update(
            chunk["block_ids"]
        )

        text_buffer = []
        text_buffer_heading = []


    for page in pages:

        blocks = (
            page.get("blocks")
            or []
        )

        for block in blocks:

            block_type = str(
                block.get("type")
                or "unknown"
            )

            text = str(
                block.get("text")
                or ""
            ).strip()

            if block_type in {
                "header",
                "page_number",
            }:
                continue

            if block_type == "paragraph_title":

                flush_text()

                level = (
                    normalize_heading_level(
                        block.get("level")
                    )
                )

                heading_stack = (
                    update_heading_stack(
                        heading_stack,
                        level,
                        text,
                    )
                )

                continue

            if block_type in {
                "text",
                "table",
                "image",
            }:
                relevant_source_blocks.add(
                    block["block_id"]
                )

            if block_type == "text":

                if not text:
                    continue

                if (
                    text_buffer
                    and text_buffer_heading
                    != heading_stack
                ):
                    flush_text()

                current_chars = sum(
                    len(
                        str(
                            x.get("text")
                            or ""
                        )
                    )
                    for x in text_buffer
                )

                if (
                    text_buffer
                    and (
                        current_chars
                        + len(text)
                        > args.max_chars
                    )
                ):
                    flush_text()

                if not text_buffer:
                    text_buffer_heading = (
                        list(
                            heading_stack
                        )
                    )

                text_buffer.append(
                    block
                )

                current_chars = sum(
                    len(
                        str(
                            x.get("text")
                            or ""
                        )
                    )
                    for x in text_buffer
                )

                if (
                    current_chars
                    >= args.target_chars
                ):
                    flush_text()

                continue

            if block_type in {
                "table",
                "image",
            }:

                flush_text()

                sequence += 1

                chunk = make_chunk(
                    sequence=sequence,
                    book_id=book_id,
                    title=title,
                    segment_id=segment_id,
                    content_type=block_type,
                    heading_path=
                        heading_stack,
                    blocks=[block],
                    source_pdf=
                        source["pdf"],
                    source_markdown=
                        source["markdown"],
                )

                chunks.append(
                    chunk
                )

                covered_source_blocks.update(
                    chunk["block_ids"]
                )

                continue

        # 不强制按页 flush。
        # 普通正文允许跨页形成语义 Chunk。

    flush_text()

    missing_source_blocks = sorted(
        relevant_source_blocks
        - covered_source_blocks
    )

    duplicate_chunk_ids = [
        chunk_id
        for chunk_id, count
        in Counter(
            x["chunk_id"]
            for x in chunks
        ).items()
        if count > 1
    ]

    duplicate_hashes = [
        digest
        for digest, count
        in Counter(
            x["content_sha256"]
            for x in chunks
        ).items()
        if count > 1
    ]

    if missing_source_blocks:
        raise RuntimeError(
            "存在没有进入 Retrieval Corpus "
            "的 text/table/image block：\n"
            + "\n".join(
                missing_source_blocks[:30]
            )
        )

    if duplicate_chunk_ids:
        raise RuntimeError(
            "存在重复 chunk_id："
            + str(
                duplicate_chunk_ids
            )
        )

    corpus_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    with chunks_path.open(
        "w",
        encoding="utf-8",
    ) as f:

        for chunk in chunks:

            f.write(
                json.dumps(
                    chunk,
                    ensure_ascii=False,
                )
            )

            f.write("\n")

    type_counts = Counter(
        x["content_type"]
        for x in chunks
    )

    image_chunk_count = sum(
        bool(x["image_paths"])
        for x in chunks
    )

    character_counts = [
        len(x["text"])
        for x in chunks
    ]

    summary = {
        "schema_version":
            "localmm-rag.corpus-summary.v1",

        "created_at":
            utc_now(),

        "book_id":
            book_id,

        "book_title":
            title,

        "segment_id":
            segment_id,

        "chunk_count":
            len(chunks),

        "chunk_types":
            dict(type_counts),

        "chunks_with_images":
            image_chunk_count,

        "source_relevant_block_count":
            len(
                relevant_source_blocks
            ),

        "covered_source_block_count":
            len(
                covered_source_blocks
            ),

        "missing_source_block_count":
            len(
                missing_source_blocks
            ),

        "duplicate_chunk_id_count":
            len(
                duplicate_chunk_ids
            ),

        "duplicate_content_hash_count":
            len(
                duplicate_hashes
            ),

        "text_characters": {
            "total":
                sum(character_counts),

            "min":
                min(
                    character_counts,
                    default=0,
                ),

            "max":
                max(
                    character_counts,
                    default=0,
                ),

            "mean":
                (
                    round(
                        sum(character_counts)
                        / len(character_counts),
                        2,
                    )
                    if character_counts
                    else 0
                ),
        },

        "chunking": {
            "target_chars":
                args.target_chars,
            "max_chars":
                args.max_chars,
            "text_strategy":
                "heading-aware block grouping",
            "table_strategy":
                "one table block per chunk",
            "image_strategy":
                "one image block per chunk",
        },
    }

    summary_path.write_text(
        json.dumps(
            summary,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    report = [
        "LocalMM-RAG Retrieval Corpus Report",
        "=" * 70,
        f"book_id: {book_id}",
        f"title: {title}",
        f"segment_id: {segment_id}",
        f"chunks: {len(chunks)}",
        (
            "source_relevant_blocks: "
            f"{len(relevant_source_blocks)}"
        ),
        (
            "covered_source_blocks: "
            f"{len(covered_source_blocks)}"
        ),
        (
            "missing_source_blocks: "
            f"{len(missing_source_blocks)}"
        ),
        "",
        "Chunk types:",
    ]

    for key, value in (
        type_counts.most_common()
    ):
        report.append(
            f"  {key}: {value}"
        )

    report.extend(
        [
            "",
            (
                "chunks_with_images: "
                f"{image_chunk_count}"
            ),
            (
                "duplicate_chunk_ids: "
                f"{len(duplicate_chunk_ids)}"
            ),
            (
                "duplicate_content_hashes: "
                f"{len(duplicate_hashes)}"
            ),
            (
                "text_chars_total: "
                f"{sum(character_counts)}"
            ),
            (
                "text_chars_max: "
                f"{max(character_counts, default=0)}"
            ),
            "",
            "Registry modified: NO",
            "Existing books modified: NO",
            "",
            "RESULT: PASS",
        ]
    )

    report_path.write_text(
        "\n".join(report),
        encoding="utf-8-sig",
    )

    print(
        "===== LocalMM-RAG Retrieval Corpus ====="
    )
    print()
    print("Book ID          :", book_id)
    print("Title            :", title)
    print("Segment          :", segment_id)
    print()
    print(
        "Relevant blocks  :",
        len(relevant_source_blocks),
    )
    print(
        "Covered blocks   :",
        len(covered_source_blocks),
    )
    print(
        "Missing blocks   :",
        len(missing_source_blocks),
    )
    print()
    print(
        "Chunks           :",
        len(chunks),
    )

    print("Chunk types:")

    for k, v in (
        type_counts.most_common()
    ):
        print(
            f"  {k}: {v}"
        )

    print(
        "Chunks w/images  :",
        image_chunk_count,
    )

    print(
        "Duplicate IDs    :",
        len(duplicate_chunk_ids),
    )

    print(
        "Duplicate hashes :",
        len(duplicate_hashes),
    )

    print()
    print("Corpus:")
    print(chunks_path)

    print()
    print("Summary:")
    print(summary_path)

    print()
    print(
        "Registry modified: NO"
    )
    print(
        "Existing books modified: NO"
    )

    print()
    print(
        "RESULT: PASS — Retrieval Corpus"
    )


if __name__ == "__main__":
    main()
