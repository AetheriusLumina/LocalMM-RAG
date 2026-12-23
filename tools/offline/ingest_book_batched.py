from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import shutil
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parents[1]

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from providers.mineru_http import (
    MinerUHTTPProvider,
    MinerUHTTPError,
)
from book_paths import contained_path, staging_book_root


OUTPUT_FORMATS = [
    "markdown",
    "middle_json",
    "structured_content",
    "zip",
]

TERMINAL_STATUSES = {
    "completed",
    "partial",
    "failed",
    "canceled",
}


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def sha256_file(
    path: Path,
    chunk_size: int = 8 * 1024 * 1024,
) -> str:

    h = hashlib.sha256()

    with path.open("rb") as f:

        while True:

            block = f.read(
                chunk_size
            )

            if not block:
                break

            h.update(block)

    return h.hexdigest()


def load_json(
    path: Path,
) -> dict:

    return json.loads(
        path.read_text(
            encoding="utf-8-sig",
            errors="strict",
        )
    )


def atomic_json(
    path: Path,
    obj: Any,
) -> None:

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp = path.with_suffix(
        path.suffix + ".tmp"
    )

    temp.write_text(
        json.dumps(
            obj,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    temp.replace(path)


def safe_extract(
    zip_path: Path,
    destination: Path,
) -> None:

    if destination.exists():
        shutil.rmtree(
            destination
        )

    destination.mkdir(
        parents=True,
        exist_ok=False,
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


def prepare_remote_file(
    provider: MinerUHTTPProvider,
    pdf: Path,
    digest: str,
) -> tuple[str, str]:

    print("[UPLOAD] 创建/检查上传")

    upload = provider.create_upload(
        pdf,
        digest,
    )

    upload_id = upload["id"]

    status = upload.get(
        "status"
    )

    file_id = (
        provider._extract_file_id(
            upload
        )
    )

    print(
        "         upload_id =",
        upload_id,
    )

    print(
        "         status    =",
        status,
    )

    if status == "completed":

        if not file_id:

            state = provider._json(
                "GET",
                f"/v1/uploads/{upload_id}",
            )

            file_id = (
                provider._extract_file_id(
                    state
                )
            )

    elif status == "pending":

        print(
            "[UPLOAD] 上传 PDF"
        )

        try:

            provider.upload_content(
                upload_id,
                pdf,
            )

        except MinerUHTTPError as exc:

            if (
                "upload_already_terminal"
                not in str(exc)
            ):
                raise

        state = provider._json(
            "GET",
            f"/v1/uploads/{upload_id}",
        )

        file_id = (
            provider._extract_file_id(
                state
            )
            or file_id
        )

        if (
            state.get("status")
            != "completed"
        ):

            print(
                "[UPLOAD] Complete"
            )

            completed = (
                provider.complete_upload(
                    upload_id,
                    digest,
                )
            )

            file_id = (
                provider._extract_file_id(
                    completed
                )
                or file_id
            )

            if not file_id:

                state = provider._json(
                    "GET",
                    f"/v1/uploads/{upload_id}",
                )

                file_id = (
                    provider._extract_file_id(
                        state
                    )
                )

    else:

        raise RuntimeError(
            "MinerU上传状态异常："
            f"{status}"
        )

    if not file_id:

        raise RuntimeError(
            "上传完成但无法获得 file_id"
        )

    print(
        "         file_id   =",
        file_id,
    )

    return upload_id, file_id


def poll_job_resilient(
    provider: MinerUHTTPProvider,
    job_id: str,
    *,
    max_wait_seconds: int,
    interval_seconds: int = 5,
) -> dict | None:

    start = time.monotonic()

    last_status = None

    last_print = 0.0

    timeout_count = 0

    while True:

        elapsed = (
            time.monotonic()
            - start
        )

        if elapsed > max_wait_seconds:

            raise TimeoutError(
                "等待 MinerU Job 超过最大时间："
                f"{max_wait_seconds}s\n"
                f"job_id={job_id}"
            )

        try:

            job = provider.get_job(
                job_id
            )

        except MinerUHTTPError as exc:

            text = str(exc)

            if (
                "job_not_found" in text
                or "Job" in text
                and "not found" in text.lower()
            ):

                return None

            raise

        except (
            TimeoutError,
            OSError,
        ) as exc:

            timeout_count += 1

            print(
                "[WARN] 状态查询暂时失败，"
                "保留 Job 并继续重试 | "
                f"count={timeout_count} | "
                f"elapsed={elapsed:.1f}s | "
                f"{type(exc).__name__}"
            )

            time.sleep(
                interval_seconds
            )

            continue

        status = job.get(
            "status"
        )

        now = time.monotonic()

        if (
            status != last_status
            or now - last_print >= 20
        ):

            print(
                "[MinerU]",
                f"status={status}",
                "|",
                f"elapsed={elapsed:.1f}s",
            )

            last_status = status
            last_print = now

        if status in TERMINAL_STATUSES:

            return job

        time.sleep(
            interval_seconds
        )


def find_zip(
    directory: Path,
) -> Path:

    candidates = sorted(
        directory.glob("*.zip")
    )

    if len(candidates) != 1:

        candidates = sorted(
            directory.rglob("*.zip")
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


def find_unpacked_root(
    destination: Path,
) -> Path:

    direct = (
        destination
        / "middle_json.json"
    )

    if direct.is_file():
        return destination

    candidates = list(
        destination.rglob(
            "middle_json.json"
        )
    )

    if len(candidates) != 1:

        raise RuntimeError(
            "无法唯一确定解压后的 "
            "middle_json.json"
        )

    return candidates[0].parent


def validate_unpacked(
    root: Path,
    expected_pages: int,
) -> dict:

    required = [
        "markdown.md",
        "middle_json.json",
        "model_output.json",
        "structured_content.json",
    ]

    missing = [
        name
        for name in required
        if not (
            root / name
        ).is_file()
    ]

    if missing:

        raise RuntimeError(
            "MinerU ZIP缺少文件："
            + ", ".join(missing)
        )

    middle = load_json(
        root
        / "middle_json.json"
    )

    pages = middle.get(
        "pages"
    )

    if not isinstance(
        pages,
        list,
    ):

        raise RuntimeError(
            "middle_json pages无效"
        )

    if len(pages) != expected_pages:

        raise RuntimeError(
            "Batch解析页数错误："
            f"expected={expected_pages}, "
            f"actual={len(pages)}"
        )

    images_dir = (
        root / "images"
    )

    image_count = 0

    if images_dir.is_dir():

        image_count = sum(
            1
            for path
            in images_dir.rglob("*")
            if path.is_file()
        )

    return {
        "page_count":
            len(pages),

        "image_count":
            image_count,
    }


def make_batch_plan(
    page_count: int,
    core_pages: int,
    overlap: int,
) -> list[dict]:

    batches = []

    core_start = 1

    index = 1

    while core_start <= page_count:

        core_end = min(
            page_count,
            core_start
            + core_pages
            - 1,
        )

        parse_start = max(
            1,
            core_start - overlap,
        )

        parse_end = min(
            page_count,
            core_end + overlap,
        )

        batches.append(
            {
                "batch_id":
                    f"batch_{index:03d}",

                "core_start":
                    core_start,

                "core_end":
                    core_end,

                "parse_start":
                    parse_start,

                "parse_end":
                    parse_end,

                "page_range":
                    (
                        f"{parse_start}-"
                        f"{parse_end}"
                    ),

                "expected_parse_pages":
                    (
                        parse_end
                        - parse_start
                        + 1
                    ),

                "status":
                    "pending",

                "attempts":
                    [],
            }
        )

        core_start = (
            core_end + 1
        )

        index += 1

    return batches


def get_batch(
    manifest: dict,
    batch_id: str,
) -> dict:

    for item in manifest[
        "batches"
    ]:

        if (
            item["batch_id"]
            == batch_id
        ):
            return item

    raise KeyError(
        batch_id
    )


def batch_is_complete(
    book_root: Path,
    batch: dict,
) -> bool:

    if (
        batch.get("status")
        != "completed"
    ):
        return False

    active = batch.get(
        "completed_attempt"
    )

    if not active:
        return False

    unpacked = (
        book_root
        / "batches"
        / batch["batch_id"]
        / active
        / "unpacked"
    )

    if not unpacked.is_dir():
        return False

    try:

        root = find_unpacked_root(
            unpacked
        )

        validate_unpacked(
            root,
            batch[
                "expected_parse_pages"
            ],
        )

    except Exception:
        return False

    return True


def run_attempt(
    *,
    provider: MinerUHTTPProvider,
    file_id: str,
    book_root: Path,
    manifest_path: Path,
    manifest: dict,
    batch_id: str,
    tier: str,
    ocr_mode: str,
    max_wait_seconds: int,
) -> None:

    batch = get_batch(
        manifest,
        batch_id,
    )

    # --------------------------------------------------
    # 尝试恢复本地记录中的最后一个运行中 Job
    # --------------------------------------------------

    active_attempt = None

    if batch["attempts"]:

        last = (
            batch["attempts"][-1]
        )

        if (
            last.get("status")
            == "running"
            and last.get("job_id")
        ):

            active_attempt = last

            print(
                "      检测到未完成 Job：",
                last["job_id"],
            )

            final = (
                poll_job_resilient(
                    provider,
                    last["job_id"],
                    max_wait_seconds=
                        max_wait_seconds,
                )
            )

            if final is None:

                print(
                    "      旧 Job 已不存在，"
                    "创建新 attempt"
                )

                last[
                    "status"
                ] = "lost"

                last[
                    "ended_at"
                ] = utc_now()

                atomic_json(
                    manifest_path,
                    manifest,
                )

                active_attempt = None

            else:

                active_attempt[
                    "final_job"
                ] = final

    # --------------------------------------------------
    # 创建新 Job
    # --------------------------------------------------

    if active_attempt is None:

        attempt_no = (
            len(batch["attempts"])
            + 1
        )

        attempt_name = (
            f"attempt_{attempt_no:03d}"
        )

        attempt_root = (
            book_root
            / "batches"
            / batch_id
            / attempt_name
        )

        raw_dir = (
            attempt_root / "raw"
        )

        raw_dir.mkdir(
            parents=True,
            exist_ok=False,
        )

        print(
            "      创建 Job |",
            batch["page_range"],
        )

        job = provider.create_job(
            file_id,
            tier=tier,
            ocr_mode=ocr_mode,
            output_formats=
                OUTPUT_FORMATS,
            page_range=
                batch["page_range"],
        )

        job_id = job[
            "job_id"
        ]

        active_attempt = {
            "attempt":
                attempt_name,

            "started_at":
                utc_now(),

            "file_id":
                file_id,

            "job_id":
                job_id,

            "status":
                "running",

            "page_range":
                batch[
                    "page_range"
                ],
        }

        batch[
            "attempts"
        ].append(
            active_attempt
        )

        batch[
            "status"
        ] = "running"

        atomic_json(
            manifest_path,
            manifest,
        )

        print(
            "      job_id =",
            job_id,
        )

        final = poll_job_resilient(
            provider,
            job_id,
            max_wait_seconds=
                max_wait_seconds,
        )

        if final is None:

            active_attempt[
                "status"
            ] = "lost"

            active_attempt[
                "ended_at"
            ] = utc_now()

            batch[
                "status"
            ] = "pending"

            atomic_json(
                manifest_path,
                manifest,
            )

            raise RuntimeError(
                "刚创建的 Job 不存在："
                f"{job_id}"
            )

        active_attempt[
            "final_job"
        ] = final

    # --------------------------------------------------
    # 处理 Terminal Job
    # --------------------------------------------------

    final = active_attempt[
        "final_job"
    ]

    status = final.get(
        "status"
    )

    if status not in {
        "completed",
        "partial",
    }:

        active_attempt[
            "status"
        ] = status or "failed"

        active_attempt[
            "ended_at"
        ] = utc_now()

        batch[
            "status"
        ] = "failed"

        atomic_json(
            manifest_path,
            manifest,
        )

        raise RuntimeError(
            "MinerU Batch失败：\n"
            + json.dumps(
                final,
                ensure_ascii=False,
                indent=2,
            )
        )

    attempt_name = (
        active_attempt[
            "attempt"
        ]
    )

    attempt_root = (
        book_root
        / "batches"
        / batch_id
        / attempt_name
    )

    raw_dir = (
        attempt_root / "raw"
    )

    unpacked_dir = (
        attempt_root
        / "unpacked"
    )

    raw_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    print(
        "      下载输出"
    )

    saved = (
        provider.save_outputs(
            final,
            raw_dir,
        )
    )

    zip_path = find_zip(
        raw_dir
    )

    safe_extract(
        zip_path,
        unpacked_dir,
    )

    unpacked_root = (
        find_unpacked_root(
            unpacked_dir
        )
    )

    validation = (
        validate_unpacked(
            unpacked_root,
            batch[
                "expected_parse_pages"
            ],
        )
    )

    # partial 只有在实际页数完整时才接受。
    if (
        status == "partial"
        and validation[
            "page_count"
        ]
        != batch[
            "expected_parse_pages"
        ]
    ):

        raise RuntimeError(
            "MinerU返回partial且页数不完整"
        )

    active_attempt[
        "status"
    ] = "completed"

    active_attempt[
        "job_status"
    ] = status

    active_attempt[
        "ended_at"
    ] = utc_now()

    active_attempt[
        "outputs"
    ] = saved

    active_attempt[
        "validation"
    ] = validation

    active_attempt[
        "unpacked_root"
    ] = str(
        unpacked_root
        .relative_to(
            book_root
        )
    ).replace(
        "\\",
        "/",
    )

    batch[
        "status"
    ] = "completed"

    batch[
        "completed_attempt"
    ] = attempt_name

    batch[
        "validation"
    ] = validation

    atomic_json(
        manifest_path,
        manifest,
    )


def main():

    parser = argparse.ArgumentParser(
        description=(
            "Resumable batched MinerU ingestion "
            "for long PDF documents"
        )
    )

    parser.add_argument(
        "--pdf",
        required=True,
    )

    parser.add_argument(
        "--book-id",
        required=True,
    )

    parser.add_argument(
        "--title",
        required=True,
    )

    parser.add_argument(
        "--workspace",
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

    parser.add_argument(
        "--ocr-mode",
        default="auto",
    )

    parser.add_argument(
        "--core-pages",
        type=int,
        default=25,
    )

    parser.add_argument(
        "--overlap",
        type=int,
        default=4,
    )

    parser.add_argument(
        "--max-wait-seconds",
        type=int,
        default=3600,
    )

    parser.add_argument(
        "--max-new-batches",
        type=int,
        default=0,
        help=(
            "本次运行最多新完成多少个 Batch。"
            "0 表示不限制。已完成 Batch 不计入。"
        ),
    )

    args = parser.parse_args()

    if args.max_new_batches < 0:
        raise SystemExit(
            "max-new-batches 必须 >= 0"
        )

    pdf = Path(
        args.pdf
    ).resolve()

    workspace = Path(
        args.workspace
    ).resolve()

    # Reject IDs and existing output links before reading a PDF or creating any
    # checkpoint. Resuming a legitimate book retains the original directory names.
    try:
        book_root = staging_book_root(workspace, args.book_id)
        source_dir = contained_path(book_root, 'source')
        ingestion_dir = contained_path(book_root, 'ingestion')
        manifest_path = contained_path(book_root, 'ingestion/batched_manifest.json')
        candidate_path = contained_path(book_root, 'book_candidate.json')
        staged_pdf = contained_path(book_root, 'source/' + pdf.name)
        contained_path(book_root, 'batches')
    except ValueError as error:
        raise SystemExit(str(error)) from error

    if not pdf.is_file():

        raise SystemExit(
            f"PDF不存在：{pdf}"
        )

    if args.core_pages <= 0:

        raise SystemExit(
            "core-pages 必须 > 0"
        )

    if args.overlap < 0:

        raise SystemExit(
            "overlap 必须 >= 0"
        )

    # Only a valid, contained request requires the optional PDF dependency.
    from pypdf import PdfReader
    page_count = len(
        PdfReader(
            str(pdf)
        ).pages
    )

    digest = sha256_file(
        pdf
    )

    print(
        "===== LocalMM-RAG Resumable Batched Ingestion ====="
    )

    print()

    print(
        "Book ID     :",
        args.book_id,
    )

    print(
        "Title       :",
        args.title,
    )

    print(
        "Pages       :",
        page_count,
    )

    print(
        "Core pages  :",
        args.core_pages,
    )

    print(
        "Overlap     :",
        args.overlap,
    )

    print(
        "Max job size:",
        min(
            page_count,
            args.core_pages
            + 2 * args.overlap,
        ),
    )

    print(
        "SHA256      :",
        digest,
    )

    print(
        "Book root   :",
        book_root,
    )

    print()

    # --------------------------------------------------
    # 初始化 / Resume
    # --------------------------------------------------

    if manifest_path.is_file():

        print(
            "[RESUME] 读取已有 checkpoint"
        )

        manifest = load_json(
            manifest_path
        )

        source = manifest.get(
            "source",
            {}
        )

        config = manifest.get(
            "config",
            {}
        )

        if (
            source.get("sha256")
            != digest
        ):

            raise RuntimeError(
                "已有 checkpoint 的 PDF SHA256 "
                "与当前输入不同"
            )

        expected_config = {
            "tier":
                args.tier,

            "ocr_mode":
                args.ocr_mode,

            "core_pages":
                args.core_pages,

            "overlap":
                args.overlap,
        }

        for key, value in (
            expected_config.items()
        ):

            if (
                config.get(key)
                != value
            ):

                raise RuntimeError(
                    "Resume配置不一致："
                    f"{key}: "
                    f"{config.get(key)} "
                    f"!= {value}"
                )

    else:

        print(
            "[INIT] 创建新 checkpoint"
        )

        source_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        ingestion_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        if staged_pdf.exists():

            if (
                sha256_file(
                    staged_pdf
                )
                != digest
            ):

                raise RuntimeError(
                    "Staged PDF已存在但SHA256不同"
                )

        else:

            shutil.copy2(
                pdf,
                staged_pdf,
            )

        manifest = {
            "schema_version":
                "localmm-rag.batched-ingestion.v1",

            "created_at":
                utc_now(),

            "updated_at":
                utc_now(),

            "status":
                "running",

            "book_id":
                args.book_id,

            "title":
                args.title,

            "source": {
                "input_pdf":
                    str(pdf),

                "staged_pdf":
                    str(
                        staged_pdf
                        .relative_to(
                            book_root
                        )
                    ).replace(
                        "\\",
                        "/",
                    ),

                "page_count":
                    page_count,

                "bytes":
                    pdf.stat().st_size,

                "sha256":
                    digest,
            },

            "config": {
                "parser":
                    "MinerU",

                "tier":
                    args.tier,

                "ocr_mode":
                    args.ocr_mode,

                "core_pages":
                    args.core_pages,

                "overlap":
                    args.overlap,

                "output_formats":
                    OUTPUT_FORMATS,

                "canonical_evidence":
                    "original_pdf_page",
            },

            "batches":
                make_batch_plan(
                    page_count,
                    args.core_pages,
                    args.overlap,
                ),
        }

        atomic_json(
            manifest_path,
            manifest,
        )

        atomic_json(
            candidate_path,
            {
                "book_id":
                    args.book_id,

                "title":
                    args.title,

                "source_pdf":
                    str(
                        staged_pdf
                        .relative_to(
                            book_root
                        )
                    ).replace(
                        "\\",
                        "/",
                    ),

                "page_count":
                    page_count,

                "sha256":
                    digest,

                "parser":
                    "MinerU",

                "parser_strategy":
                    "resumable_batched",

                "registered":
                    False,
            },
        )

    if not staged_pdf.is_file():

        staged_pdf.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        shutil.copy2(
            pdf,
            staged_pdf,
        )

    # --------------------------------------------------
    # 检查已完成批次
    # --------------------------------------------------

    completed_before = 0

    for batch in manifest[
        "batches"
    ]:

        if batch_is_complete(
            book_root,
            batch,
        ):

            completed_before += 1

        elif (
            batch.get("status")
            == "completed"
        ):

            # 状态写了completed但文件不完整，
            # 自动退回pending。
            batch["status"] = (
                "pending"
            )

            batch.pop(
                "completed_attempt",
                None,
            )

    manifest[
        "updated_at"
    ] = utc_now()

    atomic_json(
        manifest_path,
        manifest,
    )

    print(
        "[CHECKPOINT] 已完成批次：",
        f"{completed_before}/"
        f"{len(manifest['batches'])}",
    )

    # --------------------------------------------------
    # 每次运行重新取得可用 file_id。
    # file_id 不作为跨 Docker 重启的可靠 checkpoint。
    # --------------------------------------------------

    provider = create_provider(
        args.base_url
    )

    upload_id, file_id = (
        prepare_remote_file(
            provider,
            staged_pdf,
            digest,
        )
    )

    manifest[
        "current_runtime_upload"
    ] = {
        "upload_id":
            upload_id,

        "file_id":
            file_id,

        "created_at":
            utc_now(),
    }

    atomic_json(
        manifest_path,
        manifest,
    )

    # --------------------------------------------------
    # 顺序执行 batches
    # --------------------------------------------------

    total_batches = len(
        manifest["batches"]
    )

    newly_completed = 0

    stopped_by_limit = False

    for number, batch in enumerate(
        manifest["batches"],
        start=1,
    ):

        batch_id = (
            batch["batch_id"]
        )

        print()
        print(
            "=" * 76
        )

        print(
            f"[{number}/{total_batches}] "
            f"{batch_id}"
        )

        print(
            "Core :",
            (
                f"{batch['core_start']}-"
                f"{batch['core_end']}"
            ),
        )

        print(
            "Parse:",
            batch["page_range"],
        )

        if batch_is_complete(
            book_root,
            batch,
        ):

            print(
                "      CHECKPOINT HIT — 跳过"
            )

            continue

        if (
            args.max_new_batches > 0
            and newly_completed
            >= args.max_new_batches
        ):

            print(
                "      本次新批次数量已达到限制，停止。"
            )

            stopped_by_limit = True
            break

        try:

            run_attempt(
                provider=provider,
                file_id=file_id,
                book_root=book_root,
                manifest_path=
                    manifest_path,
                manifest=manifest,
                batch_id=batch_id,
                tier=args.tier,
                ocr_mode=
                    args.ocr_mode,
                max_wait_seconds=
                    args.max_wait_seconds,
            )

        except Exception as exc:

            manifest[
                "status"
            ] = "interrupted"

            manifest[
                "updated_at"
            ] = utc_now()

            manifest[
                "last_error"
            ] = {
                "batch_id":
                    batch_id,

                "type":
                    type(exc).__name__,

                "message":
                    str(exc),

                "time":
                    utc_now(),
            }

            atomic_json(
                manifest_path,
                manifest,
            )

            print()
            print(
                "===== BATCHED INGESTION INTERRUPTED ====="
            )

            print(
                "Batch:",
                batch_id,
            )

            print(
                "Error:",
                repr(exc),
            )

            print()
            print(
                "已完成批次不会丢失。"
            )

            print(
                "修复环境后重新运行同一条命令即可继续。"
            )

            raise

        manifest[
            "updated_at"
        ] = utc_now()

        atomic_json(
            manifest_path,
            manifest,
        )

        newly_completed += 1

        validation = batch.get(
            "validation",
            {}
        )

        print(
            "      COMPLETE | pages =",
            validation.get(
                "page_count"
            ),
            "| images =",
            validation.get(
                "image_count"
            ),
        )

    # --------------------------------------------------
    # 用户主动限制本次批次数量时，这是正常暂停，
    # 不是 ingestion failure。
    # --------------------------------------------------

    if stopped_by_limit:

        manifest[
            "status"
        ] = "paused"

        manifest[
            "updated_at"
        ] = utc_now()

        manifest[
            "pause_reason"
        ] = (
            "max_new_batches"
        )

        atomic_json(
            manifest_path,
            manifest,
        )

        completed_now = sum(
            batch_is_complete(
                book_root,
                batch,
            )
            for batch
            in manifest["batches"]
        )

        print()
        print(
            "=" * 76
        )

        print(
            "===== BATCHED INGESTION PAUSED ====="
        )

        print()
        print(
            "Completed    :",
            f"{completed_now}/{total_batches}",
        )

        print(
            "New this run :",
            newly_completed,
        )

        print(
            "Checkpoint   :",
            manifest_path,
        )

        print()
        print(
            "RESULT: PASS — Safe checkpoint pause"
        )

        return

    # --------------------------------------------------
    # Final verification
    # --------------------------------------------------

    incomplete = [
        batch["batch_id"]
        for batch
        in manifest["batches"]
        if not batch_is_complete(
            book_root,
            batch,
        )
    ]

    if incomplete:

        raise RuntimeError(
            "仍有未完成批次："
            + ", ".join(
                incomplete
            )
        )

    manifest[
        "status"
    ] = "completed"

    manifest[
        "completed_at"
    ] = utc_now()

    manifest[
        "updated_at"
    ] = utc_now()

    manifest.pop(
        "last_error",
        None,
    )

    atomic_json(
        manifest_path,
        manifest,
    )

    print()
    print(
        "=" * 76
    )

    print(
        "===== BATCHED INGESTION PASS ====="
    )

    print()

    print(
        "Pages       :",
        page_count,
    )

    print(
        "Batches     :",
        total_batches,
    )

    print(
        "Core pages  :",
        args.core_pages,
    )

    print(
        "Overlap     :",
        args.overlap,
    )

    print(
        "Checkpoint  :",
        manifest_path,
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
        "RESULT: PASS — Resumable Batched Ingestion"
    )


if __name__ == "__main__":
    main()
