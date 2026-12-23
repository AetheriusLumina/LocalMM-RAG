from __future__ import annotations

import argparse
import copy
import inspect
import json
import shutil
import sys
import zipfile
from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any


TOOLS = Path(__file__).resolve().parents[1]

if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from providers.mineru_http import MinerUHTTPProvider
from normalize_mineru4 import (
    collect_structure,
    extract_page_blocks,
    safe_bbox,
    normalize_image_path,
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


def safe_extract(
    zip_path: Path,
    destination: Path,
) -> None:

    destination.mkdir(
        parents=True,
        exist_ok=True,
    )

    root = destination.resolve()

    with zipfile.ZipFile(
        zip_path,
        "r",
    ) as zf:

        for member in zf.infolist():

            target = (
                destination
                / member.filename
            ).resolve()

            try:
                target.relative_to(root)
            except ValueError:
                raise RuntimeError(
                    "ZIP path traversal detected: "
                    f"{member.filename}"
                )

        zf.extractall(
            destination
        )


def locate_zip(
    output_dir: Path,
) -> Path:

    candidates = sorted(
        output_dir.glob("*.zip")
    )

    if len(candidates) != 1:

        candidates = sorted(
            output_dir.rglob("*.zip")
        )

    if len(candidates) != 1:
        raise RuntimeError(
            "无法唯一确定 MinerU ZIP：\n"
            + "\n".join(
                str(x)
                for x in candidates
            )
        )

    return candidates[0]


def locate_middle_root(
    unpacked: Path,
) -> tuple[Path, Path]:

    candidates = list(
        unpacked.rglob(
            "middle_json.json"
        )
    )

    if len(candidates) != 1:
        raise RuntimeError(
            "无法唯一确定 middle_json.json：\n"
            + "\n".join(
                str(x)
                for x in candidates
            )
        )

    middle_path = candidates[0]

    return (
        middle_path,
        middle_path.parent,
    )


def create_provider(
    base_url: str,
):

    sig = inspect.signature(
        MinerUHTTPProvider
    )

    if "base_url" in sig.parameters:
        return MinerUHTTPProvider(
            base_url=base_url
        )

    return MinerUHTTPProvider()


def rewrite_image_paths_and_copy(
    node: Any,
    *,
    source_root: Path,
    merged_root: Path,
    batch_id: str,
    copied: set[str],
) -> Any:

    if isinstance(node, list):

        return [
            rewrite_image_paths_and_copy(
                item,
                source_root=source_root,
                merged_root=merged_root,
                batch_id=batch_id,
                copied=copied,
            )
            for item in node
        ]

    if not isinstance(node, dict):
        return node

    result = {}

    for key, value in node.items():

        if (
            key == "image_path"
            and isinstance(value, str)
        ):

            old_rel = normalize_image_path(
                value
            )

            if not old_rel.startswith(
                "images/"
            ):
                result[key] = value
                continue

            tail = old_rel[
                len("images/"):
            ]

            new_rel = (
                f"images/{batch_id}/{tail}"
            )

            source_file = (
                source_root
                / Path(old_rel)
            )

            destination_file = (
                merged_root
                / Path(new_rel)
            )

            if not source_file.is_file():
                raise RuntimeError(
                    "图片引用不存在：\n"
                    f"{source_file}"
                )

            destination_file.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            if new_rel not in copied:

                shutil.copy2(
                    source_file,
                    destination_file,
                )

                copied.add(
                    new_rel
                )

            result[key] = new_rel

        else:

            result[key] = (
                rewrite_image_paths_and_copy(
                    value,
                    source_root=source_root,
                    merged_root=merged_root,
                    batch_id=batch_id,
                    copied=copied,
                )
            )

    return result


def normalize_page(
    page_raw: Any,
    *,
    global_page_idx: int,
    batch_id: str,
    source_root: Path,
    merged_root: Path,
    copied: set[str],
) -> dict:

    blocks_raw = extract_page_blocks(
        page_raw
    )

    blocks = []

    page_images = set()

    for ordinal, original_block in enumerate(
        blocks_raw
    ):

        block = copy.deepcopy(
            original_block
        )

        block = (
            rewrite_image_paths_and_copy(
                block,
                source_root=source_root,
                merged_root=merged_root,
                batch_id=batch_id,
                copied=copied,
            )
        )

        block_type = str(
            block.get(
                "type",
                "unknown",
            )
        )

        bbox = safe_bbox(
            block.get("bbox")
        )

        source_index = block.get(
            "index"
        )

        if not isinstance(
            source_index,
            int,
        ):
            source_index = ordinal

        collected = collect_structure(
            block.get("content")
        )

        image_paths = []

        for image_path in (
            collected["image_paths"]
        ):

            image_path = (
                normalize_image_path(
                    image_path
                )
            )

            if (
                image_path
                not in image_paths
            ):
                image_paths.append(
                    image_path
                )

            page_images.add(
                image_path
            )

        text = "\n".join(
            collected["texts"]
        ).strip()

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
            f"overlap6"
            f"_p{global_page_idx:04d}"
            f"_b{ordinal:04d}"
        )

        blocks.append(
            {
                "block_id":
                    block_id,

                "page_idx":
                    global_page_idx,

                "pdf_page":
                    global_page_idx + 1,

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
                    collected[
                        "captions"
                    ],

                "image_paths":
                    image_paths,

                "content_types":
                    collected[
                        "content_types"
                    ],

                "batch_id":
                    batch_id,
            }
        )

    return {
        "page_idx":
            global_page_idx,

        "pdf_page":
            global_page_idx + 1,

        "printed_page":
            None,

        "block_count":
            len(blocks),

        "image_paths":
            sorted(
                page_images
            ),

        "blocks":
            blocks,

        "source_batch":
            batch_id,
    }


def page_text(
    page: dict,
) -> str:

    values = []

    for block in (
        page.get("blocks")
        or []
    ):

        text = str(
            block.get("text")
            or ""
        ).strip()

        if text:
            values.append(text)

    return "\n".join(values)


def page_type_counter(
    page: dict,
) -> Counter:

    return Counter(
        block.get("type")
        for block in (
            page.get("blocks")
            or []
        )
    )


def page_image_count(
    page: dict,
) -> int:

    return len(
        {
            path
            for block in (
                page.get("blocks")
                or []
            )
            for path in (
                block.get("image_paths")
                or []
            )
        }
    )


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--pdf",
        required=True,
    )

    parser.add_argument(
        "--baseline",
        required=True,
    )

    parser.add_argument(
        "--output-root",
        required=True,
    )

    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
    )

    parser.add_argument(
        "--tier",
        default="advanced",
    )

    args = parser.parse_args()

    pdf = Path(
        args.pdf
    ).resolve()

    baseline_path = Path(
        args.baseline
    ).resolve()

    root_base = Path(
        args.output_root
    ).resolve()

    if not pdf.is_file():
        raise SystemExit(
            f"PDF不存在：{pdf}"
        )

    if not baseline_path.is_file():
        raise SystemExit(
            f"Baseline不存在：{baseline_path}"
        )

    stamp = datetime.now().strftime(
        "%Y%m%d-%H%M%S"
    )

    run_root = (
        root_base
        / f"run_{stamp}"
    )

    run_root.mkdir(
        parents=True,
        exist_ok=False,
    )

    merged_root = (
        run_root
        / "merged"
    )

    merged_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    # --------------------------------------------------
    # 测试方案
    #
    # A:
    #   parse 1-4
    #   keep 1-3
    #
    # B:
    #   parse 3-6
    #   keep 4-6
    #
    # 第3/4页构成边界 overlap。
    # --------------------------------------------------

    batches = [
        {
            "batch_id":
                "batch_001",

            "parse_start":
                1,

            "parse_end":
                4,

            "core_start":
                1,

            "core_end":
                3,
        },
        {
            "batch_id":
                "batch_002",

            "parse_start":
                3,

            "parse_end":
                6,

            "core_start":
                4,

            "core_end":
                6,
        },
    ]

    provider = create_provider(
        args.base_url
    )

    merged_pages = {}

    copied_images = set()

    batch_reports = []

    print(
        "===== 6-page Overlap Batching Test ====="
    )
    print()

    for batch in batches:

        batch_id = batch[
            "batch_id"
        ]

        parse_start = batch[
            "parse_start"
        ]

        parse_end = batch[
            "parse_end"
        ]

        core_start = batch[
            "core_start"
        ]

        core_end = batch[
            "core_end"
        ]

        page_range = (
            f"{parse_start}-{parse_end}"
        )

        batch_root = (
            run_root
            / batch_id
        )

        raw_dir = (
            batch_root
            / "raw"
        )

        unpacked_dir = (
            batch_root
            / "unpacked"
        )

        raw_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        print(
            "=" * 72
        )
        print(
            f"{batch_id}"
        )
        print(
            "Parse range :",
            page_range,
        )
        print(
            "Core range  :",
            f"{core_start}-{core_end}",
        )
        print()

        metadata = provider.parse(
            pdf,
            raw_dir,
            tier=args.tier,
            ocr_mode="auto",
            page_range=page_range,
            output_formats=[
                "markdown",
                "middle_json",
                "structured_content",
                "zip",
            ],
            max_wait_seconds=1800,
        )

        zip_path = locate_zip(
            raw_dir
        )

        safe_extract(
            zip_path,
            unpacked_dir,
        )

        middle_path, source_root = (
            locate_middle_root(
                unpacked_dir
            )
        )

        middle = load_json(
            middle_path
        )

        pages = middle.get(
            "pages"
        )

        expected_parse_pages = (
            parse_end
            - parse_start
            + 1
        )

        if not isinstance(
            pages,
            list,
        ):
            raise RuntimeError(
                f"{batch_id}: "
                "middle_json pages无效"
            )

        if (
            len(pages)
            != expected_parse_pages
        ):
            raise RuntimeError(
                f"{batch_id}: "
                "解析页数不匹配，"
                f"expected={expected_parse_pages}, "
                f"actual={len(pages)}"
            )

        selected_globals = []

        for global_pdf_page in range(
            core_start,
            core_end + 1,
        ):

            global_page_idx = (
                global_pdf_page - 1
            )

            local_page_idx = (
                global_pdf_page
                - parse_start
            )

            if global_page_idx in (
                merged_pages
            ):
                raise RuntimeError(
                    "核心页重复："
                    f"{global_pdf_page}"
                )

            normalized = normalize_page(
                pages[local_page_idx],
                global_page_idx=
                    global_page_idx,
                batch_id=
                    batch_id,
                source_root=
                    source_root,
                merged_root=
                    merged_root,
                copied=
                    copied_images,
            )

            merged_pages[
                global_page_idx
            ] = normalized

            selected_globals.append(
                global_pdf_page
            )

        batch_reports.append(
            {
                "batch_id":
                    batch_id,

                "parse_range":
                    page_range,

                "core_range":
                    (
                        f"{core_start}-"
                        f"{core_end}"
                    ),

                "job_id":
                    metadata.get(
                        "job_id"
                    ),

                "file_id":
                    metadata.get(
                        "file_id"
                    ),

                "wall_seconds":
                    metadata.get(
                        "wall_seconds"
                    ),

                "parsed_pages":
                    len(pages),

                "selected_global_pages":
                    selected_globals,
            }
        )

        print()
        print(
            "Parsed pages :",
            len(pages),
        )
        print(
            "Selected     :",
            selected_globals,
        )
        print()

    # --------------------------------------------------
    # Merge validation
    # --------------------------------------------------

    expected_indices = list(
        range(6)
    )

    actual_indices = sorted(
        merged_pages.keys()
    )

    if (
        actual_indices
        != expected_indices
    ):
        raise RuntimeError(
            "最终全局页号不连续："
            f"{actual_indices}"
        )

    pages = [
        merged_pages[i]
        for i in expected_indices
    ]

    missing_images = []

    invalid_bboxes = []

    referenced_images = set()

    total_blocks = 0

    type_counts = Counter()

    for page in pages:

        for block in page["blocks"]:

            total_blocks += 1

            type_counts[
                block["type"]
            ] += 1

            bbox = block.get(
                "bbox"
            )

            if bbox is not None:

                if (
                    len(bbox) != 4
                    or any(
                        x < 0.0
                        or x > 1.0
                        for x in bbox
                    )
                ):
                    invalid_bboxes.append(
                        block[
                            "block_id"
                        ]
                    )

            for image_path in (
                block.get(
                    "image_paths"
                )
                or []
            ):

                referenced_images.add(
                    image_path
                )

                actual = (
                    merged_root
                    / Path(
                        image_path
                    )
                )

                if not actual.is_file():

                    missing_images.append(
                        {
                            "block_id":
                                block[
                                    "block_id"
                                ],

                            "path":
                                image_path,
                        }
                    )

    # --------------------------------------------------
    # 与一次性6页基准比较
    # --------------------------------------------------

    baseline = load_json(
        baseline_path
    )

    baseline_pages = (
        baseline.get("pages")
        or []
    )

    if len(
        baseline_pages
    ) != 6:
        raise RuntimeError(
            "Baseline不是6页："
            f"{len(baseline_pages)}"
        )

    comparisons = []

    exact_type_pages = 0
    exact_image_count_pages = 0

    for idx in range(6):

        old_page = (
            baseline_pages[idx]
        )

        new_page = pages[idx]

        old_types = (
            page_type_counter(
                old_page
            )
        )

        new_types = (
            page_type_counter(
                new_page
            )
        )

        types_equal = (
            old_types
            == new_types
        )

        if types_equal:
            exact_type_pages += 1

        old_images = (
            page_image_count(
                old_page
            )
        )

        new_images = (
            page_image_count(
                new_page
            )
        )

        image_count_equal = (
            old_images
            == new_images
        )

        if image_count_equal:
            exact_image_count_pages += 1

        old_text = page_text(
            old_page
        )

        new_text = page_text(
            new_page
        )

        ratio = (
            SequenceMatcher(
                None,
                old_text,
                new_text,
            ).ratio()
            if (
                old_text
                or new_text
            )
            else 1.0
        )

        comparisons.append(
            {
                "pdf_page":
                    idx + 1,

                "baseline_block_types":
                    dict(
                        old_types
                    ),

                "batched_block_types":
                    dict(
                        new_types
                    ),

                "block_types_equal":
                    types_equal,

                "baseline_image_count":
                    old_images,

                "batched_image_count":
                    new_images,

                "image_count_equal":
                    image_count_equal,

                "text_similarity":
                    round(
                        ratio,
                        6,
                    ),

                "source_batch":
                    new_page[
                        "source_batch"
                    ],
            }
        )

    mechanical_failures = (
        len(missing_images)
        + len(invalid_bboxes)
    )

    merged_document = {
        "schema_version":
            "localmm-rag.overlap-test.v1",

        "source_pdf":
            str(pdf),

        "strategy": {
            "core_pages":
                3,

            "overlap_context":
                "Batch A parse 1-4/core 1-3; "
                "Batch B parse 3-6/core 4-6",

            "principle":
                (
                    "Overlap pages provide parser context "
                    "but are discarded outside each "
                    "batch core."
                ),
        },

        "statistics": {
            "page_count":
                len(pages),

            "block_count":
                total_blocks,

            "block_types":
                dict(
                    type_counts
                ),

            "referenced_image_count":
                len(
                    referenced_images
                ),

            "copied_image_count":
                len(
                    copied_images
                ),

            "missing_image_count":
                len(
                    missing_images
                ),

            "invalid_bbox_count":
                len(
                    invalid_bboxes
                ),

            "baseline_exact_block_type_pages":
                exact_type_pages,

            "baseline_exact_image_count_pages":
                exact_image_count_pages,
        },

        "batches":
            batch_reports,

        "baseline_comparison":
            comparisons,

        "pages":
            pages,
    }

    document_path = (
        merged_root
        / "document.json"
    )

    write_json(
        document_path,
        merged_document,
    )

    report_path = (
        run_root
        / "overlap_report.txt"
    )

    lines = [
        "LocalMM-RAG 6-page Overlap Batching Test",
        "=" * 76,
        "",
        "Batches:",
    ]

    for item in batch_reports:

        lines.extend(
            [
                (
                    f"  {item['batch_id']}: "
                    f"parse={item['parse_range']} "
                    f"core={item['core_range']}"
                ),
                (
                    f"    job_id={item['job_id']}"
                ),
                (
                    f"    wall_seconds="
                    f"{item['wall_seconds']}"
                ),
            ]
        )

    lines.extend(
        [
            "",
            "MERGE VALIDATION",
            f"pages: {len(pages)}",
            f"blocks: {total_blocks}",
            (
                "referenced_images: "
                f"{len(referenced_images)}"
            ),
            (
                "copied_images: "
                f"{len(copied_images)}"
            ),
            (
                "missing_images: "
                f"{len(missing_images)}"
            ),
            (
                "invalid_bboxes: "
                f"{len(invalid_bboxes)}"
            ),
            "",
            "BASELINE COMPARISON",
        ]
    )

    for item in comparisons:

        lines.extend(
            [
                (
                    f"Page {item['pdf_page']}:"
                ),
                (
                    "  source_batch = "
                    f"{item['source_batch']}"
                ),
                (
                    "  block_types_equal = "
                    f"{item['block_types_equal']}"
                ),
                (
                    "  image_count = "
                    f"{item['baseline_image_count']}"
                    " -> "
                    f"{item['batched_image_count']}"
                ),
                (
                    "  text_similarity = "
                    f"{item['text_similarity']}"
                ),
            ]
        )

    lines.extend(
        [
            "",
            (
                "Exact block-type pages: "
                f"{exact_type_pages}/6"
            ),
            (
                "Exact image-count pages: "
                f"{exact_image_count_pages}/6"
            ),
            "",
        ]
    )

    if mechanical_failures == 0:

        lines.append(
            "RESULT: PASS — overlap merge mechanics"
        )

    else:

        lines.append(
            "RESULT: FAIL — overlap merge mechanics"
        )

    report_path.write_text(
        "\n".join(lines),
        encoding="utf-8-sig",
    )

    print(
        "=" * 72
    )
    print(
        "MERGED RESULT"
    )
    print(
        "=" * 72
    )
    print()
    print(
        "Pages               :",
        len(pages),
    )
    print(
        "Blocks              :",
        total_blocks,
    )
    print(
        "Referenced images   :",
        len(referenced_images),
    )
    print(
        "Copied images       :",
        len(copied_images),
    )
    print(
        "Missing images      :",
        len(missing_images),
    )
    print(
        "Invalid bboxes      :",
        len(invalid_bboxes),
    )
    print()
    print(
        "Exact block types   :",
        f"{exact_type_pages}/6",
    )
    print(
        "Exact image counts  :",
        f"{exact_image_count_pages}/6",
    )
    print()

    print(
        "Per-page comparison:"
    )

    for item in comparisons:

        print(
            "  Page",
            item["pdf_page"],
            "| batch =",
            item["source_batch"],
            "| types =",
            item["block_types_equal"],
            "| images =",
            (
                f"{item['baseline_image_count']}"
                f"->{item['batched_image_count']}"
            ),
            "| text similarity =",
            item["text_similarity"],
        )

    print()
    print("Document:")
    print(document_path)

    print()
    print("Report:")
    print(report_path)

    print()

    if mechanical_failures == 0:
        print(
            "RESULT: PASS — overlap merge mechanics"
        )
    else:
        print(
            "RESULT: FAIL — overlap merge mechanics"
        )


if __name__ == "__main__":
    main()
