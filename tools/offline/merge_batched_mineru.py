from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


IMAGE_RE = re.compile(
    r"""images/[^\s"'<>]+?\.(?:jpg|jpeg|png|webp|bmp)""",
    re.I,
)


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def load_json(
    path: Path,
) -> Any:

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


def normalize_rel(
    value: str,
) -> str:

    return (
        value
        .replace("\\", "/")
        .lstrip("./")
    )


def completed_attempt_root(
    book_root: Path,
    batch: dict,
) -> Path:

    attempt_name = batch.get(
        "completed_attempt"
    )

    if not attempt_name:

        raise RuntimeError(
            f"{batch['batch_id']} "
            "缺少 completed_attempt"
        )

    attempt = next(
        (
            item
            for item
            in batch.get(
                "attempts",
                [],
            )
            if item.get(
                "attempt"
            ) == attempt_name
        ),
        None,
    )

    if attempt is None:

        raise RuntimeError(
            f"{batch['batch_id']} "
            "找不到 completed attempt"
        )

    rel = attempt.get(
        "unpacked_root"
    )

    if not rel:

        raise RuntimeError(
            f"{batch['batch_id']} "
            "缺少 unpacked_root"
        )

    root = (
        book_root
        / Path(rel)
    )

    if not root.is_dir():

        raise RuntimeError(
            f"Batch目录不存在：{root}"
        )

    return root


class ImageRewriter:

    def __init__(
        self,
        *,
        merged_root: Path,
    ):

        self.merged_root = (
            merged_root
        )

        self.copied = set()

        self.missing = []

        self.source_to_dest = {}

    def rewrite_string(
        self,
        value: str,
        *,
        batch_id: str,
        source_root: Path,
    ) -> str:

        matches = list(
            dict.fromkeys(
                IMAGE_RE.findall(
                    value
                )
            )
        )

        for original in matches:

            old_rel = normalize_rel(
                original
            )

            if not old_rel.startswith(
                "images/"
            ):
                continue

            tail = old_rel[
                len("images/"):
            ]

            new_rel = (
                f"images/"
                f"{batch_id}/"
                f"{tail}"
            )

            source_file = (
                source_root
                / Path(old_rel)
            )

            destination_file = (
                self.merged_root
                / Path(new_rel)
            )

            map_key = (
                batch_id,
                old_rel,
            )

            if not source_file.is_file():

                self.missing.append(
                    {
                        "batch_id":
                            batch_id,

                        "source":
                            old_rel,

                        "expected":
                            str(
                                source_file
                            ),
                    }
                )

                continue

            previous = (
                self.source_to_dest
                .get(map_key)
            )

            if (
                previous is not None
                and previous != new_rel
            ):

                raise RuntimeError(
                    "图片映射不一致："
                    f"{map_key}"
                )

            self.source_to_dest[
                map_key
            ] = new_rel

            destination_file.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            if new_rel not in self.copied:

                shutil.copy2(
                    source_file,
                    destination_file,
                )

                self.copied.add(
                    new_rel
                )

            value = value.replace(
                original,
                new_rel,
            )

        return value

    def rewrite(
        self,
        node: Any,
        *,
        batch_id: str,
        source_root: Path,
    ) -> Any:

        if isinstance(
            node,
            str,
        ):

            return self.rewrite_string(
                node,
                batch_id=
                    batch_id,
                source_root=
                    source_root,
            )

        if isinstance(
            node,
            list,
        ):

            return [
                self.rewrite(
                    item,
                    batch_id=
                        batch_id,
                    source_root=
                        source_root,
                )
                for item in node
            ]

        if isinstance(
            node,
            dict,
        ):

            return {
                key:
                    self.rewrite(
                        value,
                        batch_id=
                            batch_id,
                        source_root=
                            source_root,
                    )
                for key, value
                in node.items()
            }

        return node


def make_template(
    source: dict,
) -> dict:

    result = {}

    for key, value in (
        source.items()
    ):

        if key in {
            "pages",
            "page_index_map",
            "metadata",
            "extensions",
            "is_full_document",
        }:
            continue

        result[key] = copy.deepcopy(
            value
        )

    return result


def merge_extensions(
    original: Any,
    *,
    source_pdf: str,
    page_count: int,
    batch_count: int,
) -> dict:

    if isinstance(
        original,
        dict,
    ):

        result = copy.deepcopy(
            original
        )

    else:

        result = {}

    result[
        "localmm_rag_merge"
    ] = {
        "strategy":
            "resumable_batched_core_merge",

        "created_at":
            utc_now(),

        "source_pdf":
            source_pdf,

        "page_count":
            page_count,

        "batch_count":
            batch_count,

        "page_indexing":
            "original_pdf_zero_based",

        "canonical_evidence":
            "original_pdf_page",
    }

    return result


def merged_metadata(
    original: Any,
    *,
    source_pdf: str,
    page_count: int,
    batch_count: int,
) -> dict:

    # 不把 Batch 级 page_range 等信息伪装成
    # 整本书 metadata。
    #
    # 原始 metadata 作为 provenance 留存，
    # 但明确放进 source_batch_metadata。
    return {
        "localmm_rag": {
            "document_type":
                "merged_batched_mineru",

            "source_pdf":
                source_pdf,

            "page_count":
                page_count,

            "batch_count":
                batch_count,

            "created_at":
                utc_now(),

            "canonical_evidence":
                "original_pdf_page",
        },

        "source_batch_metadata":
            copy.deepcopy(
                original
            ),
    }


def extract_global_pages(
    obj: dict,
    *,
    expected_global:
        set[int],
    label: str,
) -> list:

    pages = obj.get(
        "pages"
    )

    if not isinstance(
        pages,
        list,
    ):

        raise RuntimeError(
            f"{label}: pages无效"
        )

    selected = []

    found = set()

    for page in pages:

        if not isinstance(
            page,
            dict,
        ):

            raise RuntimeError(
                f"{label}: "
                "page不是dict"
            )

        page_idx = page.get(
            "page_idx"
        )

        if not isinstance(
            page_idx,
            int,
        ):

            raise RuntimeError(
                f"{label}: "
                "page_idx缺失或无效"
            )

        if page_idx in expected_global:

            if page_idx in found:

                raise RuntimeError(
                    f"{label}: "
                    f"重复page_idx="
                    f"{page_idx}"
                )

            found.add(
                page_idx
            )

            selected.append(
                page
            )

    if found != expected_global:

        missing = sorted(
            expected_global
            - found
        )

        extra = sorted(
            found
            - expected_global
        )

        raise RuntimeError(
            f"{label}: core页不匹配\n"
            f"missing={missing}\n"
            f"extra={extra}"
        )

    selected.sort(
        key=lambda x:
            x["page_idx"]
    )

    return selected


def extract_model_pages(
    obj: dict,
    *,
    expected_global:
        set[int],
    label: str,
) -> tuple[list, list[int]]:

    pages = obj.get(
        "pages"
    )

    page_index_map = obj.get(
        "page_index_map"
    )

    if not isinstance(
        pages,
        list,
    ):

        raise RuntimeError(
            f"{label}: model pages无效"
        )

    if not isinstance(
        page_index_map,
        list,
    ):

        raise RuntimeError(
            f"{label}: "
            "page_index_map无效"
        )

    if (
        len(pages)
        != len(page_index_map)
    ):

        raise RuntimeError(
            f"{label}: "
            "model pages与"
            "page_index_map长度不一致"
        )

    selected = []

    for global_idx, page in zip(
        page_index_map,
        pages,
    ):

        if not isinstance(
            global_idx,
            int,
        ):

            raise RuntimeError(
                f"{label}: "
                "page_index_map含非整数"
            )

        if global_idx in expected_global:

            selected.append(
                (
                    global_idx,
                    page,
                )
            )

    found = {
        idx
        for idx, _
        in selected
    }

    if found != expected_global:

        missing = sorted(
            expected_global
            - found
        )

        raise RuntimeError(
            f"{label}: "
            "model core页缺失："
            f"{missing}"
        )

    if len(selected) != len(
        expected_global
    ):

        raise RuntimeError(
            f"{label}: "
            "model core页存在重复"
        )

    selected.sort(
        key=lambda item:
            item[0]
    )

    return (
        [
            page
            for _, page
            in selected
        ],
        [
            idx
            for idx, _
            in selected
        ],
    )


def collect_image_refs(
    node: Any,
) -> set[str]:

    refs = set()

    def walk(value):

        if isinstance(
            value,
            str,
        ):

            for match in (
                IMAGE_RE.findall(
                    value
                )
            ):

                refs.add(
                    normalize_rel(
                        match
                    )
                )

        elif isinstance(
            value,
            list,
        ):

            for item in value:
                walk(item)

        elif isinstance(
            value,
            dict,
        ):

            for item in (
                value.values()
            ):
                walk(item)

    walk(node)

    return refs


def generate_markdown(
    middle_pages: list[dict],
) -> str:

    # 这是 merge 后的审计型 Markdown，
    # canonical source 仍然是原始 PDF。
    #
    # 不尝试伪装成 MinerU 原生逐页 Markdown。
    lines = [
        "<!--",
        "LocalMM-RAG merged Markdown view.",
        (
            "Canonical visual evidence: "
            "original source PDF pages."
        ),
        "-->",
        "",
    ]

    for page in middle_pages:

        page_idx = page[
            "page_idx"
        ]

        pdf_page = (
            page_idx + 1
        )

        lines.extend(
            [
                "",
                (
                    f"<!-- PDF_PAGE:"
                    f"{pdf_page} -->"
                ),
                "",
                (
                    f"## PDF Page "
                    f"{pdf_page}"
                ),
                "",
            ]
        )

        blocks = (
            page.get("blocks")
            or []
        )

        for block in blocks:

            def walk(value):

                if isinstance(
                    value,
                    str,
                ):

                    value = (
                        value.strip()
                    )

                    if value:
                        lines.append(
                            value
                        )

                elif isinstance(
                    value,
                    list,
                ):

                    for item in value:
                        walk(item)

                elif isinstance(
                    value,
                    dict,
                ):

                    # 优先处理常见文本字段，
                    # 防止把 bbox/index 数字输出。
                    preferred = [
                        "text",
                        "content",
                        "caption",
                        "html",
                        "image_path",
                    ]

                    seen = False

                    for key in preferred:

                        if key in value:

                            walk(
                                value[key]
                            )

                            seen = True

                    if not seen:

                        for key, item in (
                            value.items()
                        ):

                            if key in {
                                "bbox",
                                "index",
                                "page_idx",
                                "level",
                            }:
                                continue

                            walk(item)

            walk(block)

            lines.append("")

    return "\n".join(
        lines
    )


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--book-root",
        required=True,
    )

    parser.add_argument(
        "--force",
        action="store_true",
    )

    args = parser.parse_args()

    book_root = Path(
        args.book_root
    ).resolve()

    batched_manifest_path = (
        book_root
        / "ingestion"
        / "batched_manifest.json"
    )

    candidate_path = (
        book_root
        / "book_candidate.json"
    )

    if not batched_manifest_path.is_file():

        raise SystemExit(
            "缺少 batched_manifest.json"
        )

    manifest = load_json(
        batched_manifest_path
    )

    if (
        manifest.get("status")
        != "completed"
    ):

        raise SystemExit(
            "Batched ingestion尚未完成"
        )

    batches = (
        manifest.get("batches")
        or []
    )

    if not batches:

        raise SystemExit(
            "manifest中没有Batch"
        )

    source_info = (
        manifest.get(
            "source",
            {}
        )
    )

    total_pages = int(
        source_info.get(
            "page_count",
            0,
        )
    )

    if total_pages <= 0:

        raise RuntimeError(
            "无效page_count"
        )

    staged_pdf_rel = (
        source_info.get(
            "staged_pdf"
        )
    )

    if not staged_pdf_rel:

        raise RuntimeError(
            "缺少staged_pdf"
        )

    staged_pdf = (
        book_root
        / Path(
            staged_pdf_rel
        )
    )

    if not staged_pdf.is_file():

        raise RuntimeError(
            f"源PDF不存在：{staged_pdf}"
        )

    merged_root = (
        book_root
        / "parsed"
        / "mineru4_unpacked"
    )

    if merged_root.exists():

        if not args.force:

            raise SystemExit(
                "Merged目录已存在，为避免覆盖停止：\n"
                f"{merged_root}\n"
                "确认需要重建时使用 --force"
            )

        shutil.rmtree(
            merged_root
        )

    merged_root.mkdir(
        parents=True,
        exist_ok=False,
    )

    rewriter = ImageRewriter(
        merged_root=
            merged_root
    )

    merged_middle_pages = []

    merged_structured_pages = []

    merged_model_pairs = []

    first_middle = None
    first_model = None
    first_structured = None

    batch_provenance = []

    print(
        "===== LocalMM-RAG MinerU Batch Merge ====="
    )

    print()

    print(
        "Book root:",
        book_root
    )

    print(
        "Pages    :",
        total_pages
    )

    print(
        "Batches  :",
        len(batches)
    )

    print()

    for batch in batches:

        batch_id = batch[
            "batch_id"
        ]

        if (
            batch.get("status")
            != "completed"
        ):

            raise RuntimeError(
                f"{batch_id} 未完成"
            )

        source_root = (
            completed_attempt_root(
                book_root,
                batch,
            )
        )

        middle = load_json(
            source_root
            / "middle_json.json"
        )

        model = load_json(
            source_root
            / "model_output.json"
        )

        structured = load_json(
            source_root
            / "structured_content.json"
        )

        if first_middle is None:
            first_middle = middle

        if first_model is None:
            first_model = model

        if first_structured is None:
            first_structured = (
                structured
            )

        core_start_zero = (
            batch[
                "core_start"
            ] - 1
        )

        core_end_zero = (
            batch[
                "core_end"
            ] - 1
        )

        expected_global = set(
            range(
                core_start_zero,
                core_end_zero + 1,
            )
        )

        middle_pages = (
            extract_global_pages(
                middle,
                expected_global=
                    expected_global,
                label=
                    f"{batch_id}/middle",
            )
        )

        structured_pages = (
            extract_global_pages(
                structured,
                expected_global=
                    expected_global,
                label=
                    f"{batch_id}/structured",
            )
        )

        (
            model_pages,
            model_indexes,
        ) = extract_model_pages(
            model,
            expected_global=
                expected_global,
            label=
                f"{batch_id}/model",
        )

        middle_pages = (
            rewriter.rewrite(
                middle_pages,
                batch_id=
                    batch_id,
                source_root=
                    source_root,
            )
        )

        structured_pages = (
            rewriter.rewrite(
                structured_pages,
                batch_id=
                    batch_id,
                source_root=
                    source_root,
            )
        )

        model_pages = (
            rewriter.rewrite(
                model_pages,
                batch_id=
                    batch_id,
                source_root=
                    source_root,
            )
        )

        merged_middle_pages.extend(
            middle_pages
        )

        merged_structured_pages.extend(
            structured_pages
        )

        merged_model_pairs.extend(
            zip(
                model_indexes,
                model_pages,
            )
        )

        batch_provenance.append(
            {
                "batch_id":
                    batch_id,

                "parse_start":
                    batch[
                        "parse_start"
                    ],

                "parse_end":
                    batch[
                        "parse_end"
                    ],

                "core_start":
                    batch[
                        "core_start"
                    ],

                "core_end":
                    batch[
                        "core_end"
                    ],

                "completed_attempt":
                    batch[
                        "completed_attempt"
                    ],

                "source_root":
                    str(
                        source_root
                        .relative_to(
                            book_root
                        )
                    ).replace(
                        "\\",
                        "/",
                    ),
            }
        )

        print(
            batch_id,
            "| core",
            (
                f"{batch['core_start']}-"
                f"{batch['core_end']}"
            ),
            "| pages",
            len(middle_pages),
        )

    # --------------------------------------------------
    # 全局排序
    # --------------------------------------------------

    merged_middle_pages.sort(
        key=lambda page:
            page["page_idx"]
    )

    merged_structured_pages.sort(
        key=lambda page:
            page["page_idx"]
    )

    merged_model_pairs.sort(
        key=lambda item:
            item[0]
    )

    merged_model_indexes = [
        idx
        for idx, _
        in merged_model_pairs
    ]

    merged_model_pages = [
        page
        for _, page
        in merged_model_pairs
    ]

    expected_indexes = list(
        range(
            total_pages
        )
    )

    middle_indexes = [
        page["page_idx"]
        for page
        in merged_middle_pages
    ]

    structured_indexes = [
        page["page_idx"]
        for page
        in merged_structured_pages
    ]

    if (
        middle_indexes
        != expected_indexes
    ):

        raise RuntimeError(
            "Merged middle页号不是0.."
            f"{total_pages - 1}"
        )

    if (
        structured_indexes
        != expected_indexes
    ):

        raise RuntimeError(
            "Merged structured页号异常"
        )

    if (
        merged_model_indexes
        != expected_indexes
    ):

        raise RuntimeError(
            "Merged model page_index_map异常"
        )

    if rewriter.missing:

        raise RuntimeError(
            "Merge过程中发现缺失图片：\n"
            + json.dumps(
                rewriter.missing[
                    :50
                ],
                ensure_ascii=False,
                indent=2,
            )
        )

    # --------------------------------------------------
    # 构建三个正式JSON
    # --------------------------------------------------

    middle_out = (
        make_template(
            first_middle
        )
    )

    middle_out[
        "metadata"
    ] = merged_metadata(
        first_middle.get(
            "metadata"
        ),
        source_pdf=
            str(staged_pdf),
        page_count=
            total_pages,
        batch_count=
            len(batches),
    )

    middle_out[
        "extensions"
    ] = merge_extensions(
        first_middle.get(
            "extensions"
        ),
        source_pdf=
            str(staged_pdf),
        page_count=
            total_pages,
        batch_count=
            len(batches),
    )

    middle_out[
        "pages"
    ] = merged_middle_pages

    middle_out[
        "is_full_document"
    ] = True


    structured_out = (
        make_template(
            first_structured
        )
    )

    structured_out[
        "metadata"
    ] = merged_metadata(
        first_structured.get(
            "metadata"
        ),
        source_pdf=
            str(staged_pdf),
        page_count=
            total_pages,
        batch_count=
            len(batches),
    )

    structured_out[
        "extensions"
    ] = merge_extensions(
        first_structured.get(
            "extensions"
        ),
        source_pdf=
            str(staged_pdf),
        page_count=
            total_pages,
        batch_count=
            len(batches),
    )

    structured_out[
        "pages"
    ] = (
        merged_structured_pages
    )

    structured_out[
        "is_full_document"
    ] = True


    model_out = (
        make_template(
            first_model
        )
    )

    model_out[
        "metadata"
    ] = merged_metadata(
        first_model.get(
            "metadata"
        ),
        source_pdf=
            str(staged_pdf),
        page_count=
            total_pages,
        batch_count=
            len(batches),
    )

    model_out[
        "extensions"
    ] = merge_extensions(
        first_model.get(
            "extensions"
        ),
        source_pdf=
            str(staged_pdf),
        page_count=
            total_pages,
        batch_count=
            len(batches),
    )

    model_out[
        "pages"
    ] = merged_model_pages

    model_out[
        "page_index_map"
    ] = expected_indexes

    # --------------------------------------------------
    # 写文件
    # --------------------------------------------------

    write_json(
        merged_root
        / "middle_json.json",
        middle_out,
    )

    write_json(
        merged_root
        / "structured_content.json",
        structured_out,
    )

    write_json(
        merged_root
        / "model_output.json",
        model_out,
    )

    markdown = generate_markdown(
        merged_middle_pages
    )

    (
        merged_root
        / "markdown.md"
    ).write_text(
        markdown,
        encoding="utf-8",
    )

    # --------------------------------------------------
    # Merge-level image audit
    # --------------------------------------------------

    all_refs = set()

    for obj in [
        middle_out,
        structured_out,
        model_out,
    ]:

        all_refs.update(
            collect_image_refs(
                obj
            )
        )

    missing_after = []

    for ref in sorted(
        all_refs
    ):

        path = (
            merged_root
            / Path(ref)
        )

        if not path.is_file():

            missing_after.append(
                ref
            )

    copied_files = [
        path
        for path
        in (
            merged_root
            / "images"
        ).rglob("*")
        if path.is_file()
    ]

    merge_manifest = {
        "schema_version":
            "localmm-rag.mineru-batch-merge.v1",

        "created_at":
            utc_now(),

        "source_batched_manifest":
            str(
                batched_manifest_path
            ),

        "source_pdf":
            str(
                staged_pdf
            ),

        "page_count":
            total_pages,

        "batch_count":
            len(batches),

        "page_indexing":
            "original_pdf_zero_based",

        "canonical_evidence":
            "original_pdf_page",

        "statistics": {
            "middle_pages":
                len(
                    merged_middle_pages
                ),

            "structured_pages":
                len(
                    merged_structured_pages
                ),

            "model_pages":
                len(
                    merged_model_pages
                ),

            "model_page_index_map":
                len(
                    expected_indexes
                ),

            "copied_image_files":
                len(
                    copied_files
                ),

            "referenced_images":
                len(
                    all_refs
                ),

            "missing_images":
                len(
                    missing_after
                ),
        },

        "batches":
            batch_provenance,
    }

    write_json(
        book_root
        / "ingestion"
        / "merge_manifest.json",
        merge_manifest,
    )

    # 给现有 MinerU4 Adapter 提供 parser provenance。
    ingestion_manifest = {
        "parser": {
            "parser_name":
                "MinerU",

            "parser_version":
                "4.0.10",

            "tier":
                manifest.get(
                    "config",
                    {}
                ).get(
                    "tier",
                    "advanced",
                ),

            "ocr_mode":
                manifest.get(
                    "config",
                    {}
                ).get(
                    "ocr_mode",
                    "auto",
                ),

            "strategy":
                "resumable_batched_core_merge",
        },

        "source": {
            "pdf":
                str(
                    staged_pdf
                ),

            "page_count":
                total_pages,

            "sha256":
                source_info.get(
                    "sha256"
                ),
        },

        "merge_manifest":
            str(
                (
                    book_root
                    / "ingestion"
                    / "merge_manifest.json"
                )
            ),
    }

    write_json(
        book_root
        / "ingestion"
        / "manifest.json",
        ingestion_manifest,
    )

    # --------------------------------------------------
    # Final checks
    # --------------------------------------------------

    print()
    print(
        "===== MERGED DOCUMENT ====="
    )

    print()

    print(
        "Middle pages       :",
        len(
            merged_middle_pages
        ),
    )

    print(
        "Structured pages   :",
        len(
            merged_structured_pages
        ),
    )

    print(
        "Model pages        :",
        len(
            merged_model_pages
        ),
    )

    print(
        "Page index map     :",
        (
            f"{expected_indexes[0]}.."
            f"{expected_indexes[-1]}"
        ),
    )

    print(
        "Copied images      :",
        len(
            copied_files
        ),
    )

    print(
        "Referenced images  :",
        len(
            all_refs
        ),
    )

    print(
        "Missing images     :",
        len(
            missing_after
        ),
    )

    print(
        "Merged root        :",
        merged_root,
    )

    print()

    if missing_after:

        raise RuntimeError(
            "Merged文档仍存在缺失图片"
        )

    print(
        "RESULT: PASS — "
        "MinerU document merged"
    )


if __name__ == "__main__":
    main()
