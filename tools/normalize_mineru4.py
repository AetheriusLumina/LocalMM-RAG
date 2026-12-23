from __future__ import annotations

import argparse
import html
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


TOOLS_DIR = Path(__file__).resolve().parent

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from adapters import MinerU4Adapter


DATA_URI_RE = re.compile(
    r"""data:image/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+""",
    re.I,
)

IMAGE_PATH_RE = re.compile(
    r"""images/[A-Za-z0-9_.\-/]+\.(?:jpg|jpeg|png|webp|bmp)""",
    re.I,
)

TAG_RE = re.compile(
    r"<[^>]+>",
    re.S,
)

SPACE_RE = re.compile(
    r"[ \t\r\f\v]+"
)

MULTI_NL_RE = re.compile(
    r"\n{3,}"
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


def write_json(
    path: Path,
    obj: Any,
) -> None:

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_text(
        json.dumps(
            obj,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def clean_string(value: str) -> str:

    value = DATA_URI_RE.sub(
        "[embedded-image]",
        value,
    )

    return value


def html_to_text(value: str) -> str:

    value = clean_string(value)

    value = re.sub(
        r"</(?:p|div|tr|td|th|li|br|table|h[1-6])\s*>",
        "\n",
        value,
        flags=re.I,
    )

    value = TAG_RE.sub(
        " ",
        value,
    )

    value = html.unescape(
        value
    )

    value = SPACE_RE.sub(
        " ",
        value,
    )

    value = MULTI_NL_RE.sub(
        "\n\n",
        value,
    )

    return value.strip()


def normalize_text(value: str) -> str:

    value = clean_string(value)

    if "<" in value and ">" in value:
        value = html_to_text(value)

    value = value.replace(
        "\r\n",
        "\n",
    )

    value = value.replace(
        "\r",
        "\n",
    )

    value = SPACE_RE.sub(
        " ",
        value,
    )

    value = MULTI_NL_RE.sub(
        "\n\n",
        value,
    )

    return value.strip()


def normalize_image_path(
    value: str,
) -> str:

    return (
        value
        .replace("\\", "/")
        .lstrip("./")
    )


def collect_structure(
    node: Any,
) -> dict[str, Any]:

    texts: list[str] = []
    captions: list[str] = []
    image_paths: list[str] = []
    content_types: list[str] = []
    html_tables: list[str] = []

    def add_unique(
        collection: list[str],
        value: str,
    ):
        if (
            value
            and value not in collection
        ):
            collection.append(value)

    def visit(
        value: Any,
        parent_type: str | None = None,
    ):

        if isinstance(
            value,
            str,
        ):

            cleaned = clean_string(
                value
            )

            for match in IMAGE_PATH_RE.findall(
                cleaned
            ):
                add_unique(
                    image_paths,
                    normalize_image_path(match),
                )

            if "<table" in cleaned.lower():
                add_unique(
                    html_tables,
                    cleaned.strip(),
                )

            text = normalize_text(
                cleaned
            )

            if text:
                add_unique(
                    texts,
                    text,
                )

                if (
                    parent_type
                    and "caption"
                    in parent_type.lower()
                ):
                    add_unique(
                        captions,
                        text,
                    )

            return

        if isinstance(
            value,
            list,
        ):
            for item in value:
                visit(
                    item,
                    parent_type,
                )

            return

        if not isinstance(
            value,
            dict,
        ):
            return

        node_type = value.get(
            "type"
        )

        if isinstance(
            node_type,
            str,
        ):
            add_unique(
                content_types,
                node_type,
            )

        image_path = value.get(
            "image_path"
        )

        if isinstance(
            image_path,
            str,
        ):
            add_unique(
                image_paths,
                normalize_image_path(
                    image_path
                ),
            )

        # caption 是一种语义上下文。
        #
        # MinerU 4 常见结构：
        #
        # image
        #   -> image_caption
        #       -> text
        #           -> content
        #
        # 如果递归到 text 节点时直接把 parent_type
        # 改成 "text"，就会丢失 image_caption 信息。
        #
        # 因此一旦进入 caption 节点，就把 caption
        # 上下文一直向下传播到字符串叶节点。
        if (
            isinstance(node_type, str)
            and "caption" in node_type.lower()
        ):
            semantic_parent = node_type
        else:
            semantic_parent = parent_type

        for key, child in value.items():

            if key in {
                "bbox",
                "index",
                "image_path",
                "type",
                "level",
                "sub_type",
            }:
                continue

            visit(
                child,
                semantic_parent,
            )

    visit(node)

    return {
        "texts": texts,
        "captions": captions,
        "image_paths": image_paths,
        "content_types": content_types,
        "html_tables": html_tables,
    }


def extract_page_blocks(
    page: Any,
) -> list[dict]:

    if isinstance(
        page,
        list,
    ):
        return [
            x
            for x in page
            if isinstance(x, dict)
        ]

    if isinstance(
        page,
        dict,
    ):

        for key in (
            "blocks",
            "content",
        ):
            value = page.get(
                key
            )

            if isinstance(
                value,
                list,
            ):
                return [
                    x
                    for x in value
                    if isinstance(x, dict)
                ]

    return []


def safe_bbox(
    value: Any,
) -> list[float] | None:

    if not isinstance(
        value,
        list,
    ):
        return None

    if len(value) != 4:
        return None

    result = []

    for item in value:

        if not isinstance(
            item,
            (int, float),
        ):
            return None

        result.append(
            float(item)
        )

    return result


def relative(
    path: Path,
    root: Path,
) -> str:

    try:
        return str(
            path.resolve().relative_to(
                root.resolve()
            )
        ).replace("\\", "/")

    except ValueError:
        return str(
            path.resolve()
        )


def load_candidate(
    book_root: Path,
) -> dict:

    path = (
        book_root
        / "book_candidate.json"
    )

    if not path.is_file():
        return {}

    return load_json(path)


def main():

    parser = argparse.ArgumentParser(
        description=(
            "Normalize MinerU 4 parsed output "
            "into LocalMM-RAG document schema"
        )
    )

    parser.add_argument(
        "--book-root",
        required=True,
    )

    parser.add_argument(
        "--segment-id",
        default="main",
    )

    args = parser.parse_args()

    book_root = Path(
        args.book_root
    ).resolve()

    parsed_root = (
        book_root
        / "parsed"
        / "mineru4_unpacked"
    )

    output_root = (
        book_root
        / "normalized"
    )

    document_path = (
        output_root
        / "document.json"
    )

    report_path = (
        output_root
        / "normalization_report.txt"
    )

    if document_path.exists():
        raise SystemExit(
            "normalized/document.json 已存在，"
            "为避免覆盖而停止：\n"
            f"{document_path}"
        )

    print(
        "===== LocalMM-RAG MinerU4 Normalization ====="
    )
    print()

    adapter = MinerU4Adapter()

    segments = adapter.inspect(
        parsed_root,
        segment_id=args.segment_id,
    )

    if len(segments) != 1:
        raise RuntimeError(
            "当前 MinerU4Adapter 应返回1个 Segment"
        )

    segment = segments[0]

    candidate = load_candidate(
        book_root
    )

    book_id = (
        candidate.get("book_id")
        or book_root.name
    )

    title = (
        candidate.get("title")
        or book_id
    )

    print(
        "Book ID       :",
        book_id,
    )
    print(
        "Title         :",
        title,
    )
    print(
        "Segment       :",
        segment.segment_id,
    )
    print(
        "Pages         :",
        segment.page_count,
    )
    print(
        "Image files   :",
        segment.image_count,
    )
    print()

    middle = load_json(
        segment.layout
    )

    pages_raw = (
        middle.get("pages")
        or []
    )

    all_image_files = {
        relative(
            path,
            parsed_root,
        )
        for path in segment.images.rglob("*")
        if path.is_file()
    }

    type_counts = Counter()

    normalized_pages = []

    all_referenced_images = set()

    bbox_invalid = []

    block_total = 0

    for page_idx, page_raw in enumerate(
        pages_raw
    ):

        source_blocks = (
            extract_page_blocks(
                page_raw
            )
        )

        normalized_blocks = []

        page_images = set()

        for ordinal, block in enumerate(
            source_blocks
        ):

            block_total += 1

            block_type = str(
                block.get(
                    "type",
                    "unknown",
                )
            )

            type_counts[
                block_type
            ] += 1

            source_index = block.get(
                "index"
            )

            if not isinstance(
                source_index,
                int,
            ):
                source_index = ordinal

            bbox = safe_bbox(
                block.get("bbox")
            )

            if bbox is None:
                bbox_invalid.append(
                    {
                        "page_idx": page_idx,
                        "ordinal": ordinal,
                        "reason":
                            "missing_or_invalid",
                    }
                )

            else:
                if any(
                    x < 0.0 or x > 1.0
                    for x in bbox
                ):
                    bbox_invalid.append(
                        {
                            "page_idx":
                                page_idx,
                            "ordinal":
                                ordinal,
                            "bbox":
                                bbox,
                            "reason":
                                "outside_0_1",
                        }
                    )

            collected = (
                collect_structure(
                    block.get(
                        "content"
                    )
                )
            )

            image_paths = []

            for image_path in (
                collected[
                    "image_paths"
                ]
            ):

                image_path = (
                    normalize_image_path(
                        image_path
                    )
                )

                if not image_path.startswith(
                    "images/"
                ):
                    continue

                if image_path not in image_paths:
                    image_paths.append(
                        image_path
                    )

                page_images.add(
                    image_path
                )

                all_referenced_images.add(
                    image_path
                )

            text = "\n".join(
                collected["texts"]
            ).strip()

            captions = (
                collected["captions"]
            )

            html_table = None

            if collected[
                "html_tables"
            ]:
                html_table = (
                    collected[
                        "html_tables"
                    ][0]
                )

            block_id = (
                f"{args.segment_id}"
                f"_p{page_idx:04d}"
                f"_b{ordinal:04d}"
            )

            normalized_blocks.append(
                {
                    "block_id":
                        block_id,
                    "page_idx":
                        page_idx,
                    "pdf_page":
                        page_idx + 1,
                    "ordinal":
                        ordinal,
                    "source_index":
                        source_index,
                    "type":
                        block_type,
                    "sub_type":
                        block.get(
                            "sub_type"
                        ),
                    "level":
                        block.get(
                            "level"
                        ),
                    "bbox":
                        bbox,
                    "text":
                        text,
                    "html":
                        html_table,
                    "captions":
                        captions,
                    "image_paths":
                        image_paths,
                    "content_types":
                        collected[
                            "content_types"
                        ],
                }
            )

        normalized_pages.append(
            {
                "page_idx":
                    page_idx,
                "pdf_page":
                    page_idx + 1,
                "printed_page":
                    None,
                "block_count":
                    len(
                        normalized_blocks
                    ),
                "image_paths":
                    sorted(
                        page_images
                    ),
                "blocks":
                    normalized_blocks,
            }
        )

    missing_images = sorted(
        all_referenced_images
        - all_image_files
    )

    unreferenced_images = sorted(
        all_image_files
        - all_referenced_images
    )

    if missing_images:
        raise RuntimeError(
            "Normalized blocks 引用了"
            "不存在的图片：\n"
            + "\n".join(
                missing_images[:30]
            )
        )

    document = {
        "schema_version":
            "localmm-rag.normalized-document.v1",
        "created_at":
            utc_now(),
        "book": {
            "book_id":
                book_id,
            "title":
                title,
        },
        "segment": {
            "segment_id":
                segment.segment_id,
            "parser_name":
                segment.parser_name,
            "parser_version":
                segment.parser_version,
            "page_count":
                segment.page_count,
            "image_file_count":
                segment.image_count,
        },
        "source": {
            "pdf":
                relative(
                    segment.pdf,
                    book_root,
                ),
            "markdown":
                relative(
                    segment.markdown,
                    book_root,
                ),
            "middle_json":
                relative(
                    segment.layout,
                    book_root,
                ),
            "model_output":
                relative(
                    parsed_root
                    / "model_output.json",
                    book_root,
                ),
            "structured_content":
                relative(
                    parsed_root
                    / "structured_content.json",
                    book_root,
                ),
            "images":
                relative(
                    segment.images,
                    book_root,
                ),
        },
        "statistics": {
            "page_count":
                len(normalized_pages),
            "block_count":
                block_total,
            "block_types":
                dict(
                    type_counts
                ),
            "referenced_image_count":
                len(
                    all_referenced_images
                ),
            "image_file_count":
                len(
                    all_image_files
                ),
            "unreferenced_image_count":
                len(
                    unreferenced_images
                ),
            "invalid_bbox_count":
                len(
                    bbox_invalid
                ),
        },
        "validation": {
            "missing_image_references":
                missing_images,
            "unreferenced_images":
                unreferenced_images,
            "invalid_bboxes":
                bbox_invalid,
        },
        "pages":
            normalized_pages,
    }

    write_json(
        document_path,
        document,
    )

    report = [
        "LocalMM-RAG Normalization Report",
        "=" * 70,
        f"book_id: {book_id}",
        f"title: {title}",
        f"segment_id: {segment.segment_id}",
        f"parser: {segment.parser_name} {segment.parser_version}",
        f"pages: {len(normalized_pages)}",
        f"blocks: {block_total}",
        f"image_files: {len(all_image_files)}",
        (
            "referenced_images: "
            f"{len(all_referenced_images)}"
        ),
        (
            "unreferenced_images: "
            f"{len(unreferenced_images)}"
        ),
        (
            "missing_image_references: "
            f"{len(missing_images)}"
        ),
        (
            "invalid_bboxes: "
            f"{len(bbox_invalid)}"
        ),
        "",
        "Block types:",
    ]

    for block_type, count in (
        type_counts.most_common()
    ):
        report.append(
            f"  {block_type}: {count}"
        )

    if unreferenced_images:

        report.extend(
            [
                "",
                "First unreferenced images:",
            ]
        )

        for path in (
            unreferenced_images[:20]
        ):
            report.append(
                f"  {path}"
            )

    report.extend(
        [
            "",
            "Registry modified: NO",
            "Existing books modified: NO",
            "",
            "RESULT: PASS",
        ]
    )

    report_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    report_path.write_text(
        "\n".join(report),
        encoding="utf-8-sig",
    )

    print(
        "Normalized pages      =",
        len(normalized_pages),
    )
    print(
        "Normalized blocks     =",
        block_total,
    )
    print(
        "Image files           =",
        len(all_image_files),
    )
    print(
        "Referenced images     =",
        len(all_referenced_images),
    )
    print(
        "Unreferenced images   =",
        len(unreferenced_images),
    )
    print(
        "Missing image refs    =",
        len(missing_images),
    )
    print(
        "Invalid bboxes        =",
        len(bbox_invalid),
    )

    print()
    print("Block types:")

    for k, v in (
        type_counts.most_common()
    ):
        print(
            f"  {k}: {v}"
        )

    print()
    print(
        "Document:"
    )
    print(
        document_path
    )

    print()
    print(
        "Report:"
    )
    print(
        report_path
    )

    print()
    print(
        "Registry modified: NO"
    )
    print(
        "Existing books modified: NO"
    )
    print()
    print(
        "RESULT: PASS — Normalization"
    )


if __name__ == "__main__":
    main()
