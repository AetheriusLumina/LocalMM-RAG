from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1]

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from providers import MinerUHTTPProvider
from book_paths import BOOK_ID_RE, staging_book_root



def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()

    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)

            if not chunk:
                break

            h.update(chunk)

    return h.hexdigest()


def count_pdf_pages(path: Path) -> int:
    # Invalid arguments must be rejected without requiring the optional parser.
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    return len(reader.pages)


def relative_to_root(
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
        return str(path.resolve())


def find_duplicate_hash(
    workspace: Path,
    digest: str,
    ignore_root: Path | None = None,
):
    candidates = []

    patterns = [
        workspace / "books",
        workspace / "staging" / "books",
    ]

    names = {
        "book.json",
        "book_candidate.json",
        "manifest.json",
    }

    for root in patterns:

        if not root.exists():
            continue

        for path in root.rglob("*.json"):

            if path.name not in names:
                continue

            if (
                ignore_root is not None
                and path.is_relative_to(
                    ignore_root
                )
            ):
                continue

            try:
                text = path.read_text(
                    encoding="utf-8-sig",
                    errors="replace",
                )
            except Exception:
                continue

            if digest in text:
                candidates.append(path)

    return candidates


def validate_json(path: Path):
    with path.open(
        "r",
        encoding="utf-8-sig",
    ) as f:
        return json.load(f)


def safe_extract_zip(
    zip_path: Path,
    destination: Path,
) -> int:

    destination.mkdir(
        parents=True,
        exist_ok=True,
    )

    destination_resolved = (
        destination.resolve()
    )

    with zipfile.ZipFile(
        zip_path,
        "r",
    ) as zf:

        members = zf.infolist()

        for member in members:

            target = (
                destination
                / member.filename
            ).resolve()

            if not target.is_relative_to(
                destination_resolved
            ):
                raise RuntimeError(
                    "ZIP包含非法路径："
                    f"{member.filename}"
                )

        zf.extractall(destination)

    return len(members)


def write_json(
    path: Path,
    data,
):
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def main():

    parser = argparse.ArgumentParser(
        description=(
            "LocalMM-RAG generic shadow "
            "book ingestion"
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
        "--tier",
        choices=[
            "flash",
            "basic",
            "standard",
            "advanced",
        ],
        default="advanced",
    )

    parser.add_argument(
        "--ocr-mode",
        choices=[
            "auto",
            "txt",
            "ocr",
        ],
        default="auto",
    )

    parser.add_argument(
        "--workspace",
        required=True,
    )

    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
    )

    args = parser.parse_args()

    pdf = Path(args.pdf).resolve()
    workspace = Path(
        args.workspace
    ).resolve()

    book_id = args.book_id.strip()
    title = args.title.strip()

    if not pdf.is_file():
        raise SystemExit(
            f"PDF不存在：{pdf}"
        )

    if pdf.suffix.lower() != ".pdf":
        raise SystemExit(
            "当前 V2-02D 只接受 PDF"
        )

    if not title:
        raise SystemExit(
            "title 不能为空"
        )

    # Validate the resolved output root before PDF parsing or directory creation.
    # This also rejects an existing staging link that leaves this workspace.
    try:
        book_root = staging_book_root(workspace, book_id)
    except ValueError as error:
        raise SystemExit(str(error)) from error

    if book_root.exists():
        raise SystemExit(
            "影子教材目录已经存在，"
            "为避免覆盖而停止：\n"
            f"{book_root}"
        )

    print(
        "===== LocalMM-RAG Shadow Ingestion ====="
    )
    print()
    print("Book ID :", book_id)
    print("Title   :", title)
    print("PDF     :", pdf)
    print("Tier    :", args.tier)
    print(
        "Registry:",
        "UNCHANGED"
    )
    print()

    print("[1/8] 检查源文件")

    source_bytes = pdf.stat().st_size
    digest = sha256_file(pdf)
    page_count = count_pdf_pages(pdf)

    print("      pages  =", page_count)
    print("      bytes  =", source_bytes)
    print("      sha256 =", digest)

    duplicates = find_duplicate_hash(
        workspace,
        digest,
    )

    if duplicates:

        print()
        print(
            "检测到 LocalMM-RAG "
            "已有相同 SHA256："
        )

        for path in duplicates:
            print(" ", path)

        raise SystemExit(
            "为防止重复导入，本次停止。"
        )

    source_dir = (
        book_root / "source"
    )

    parsed_dir = (
        book_root
        / "parsed"
        / "mineru4"
    )

    unpacked_dir = (
        book_root
        / "parsed"
        / "mineru4_unpacked"
    )

    ingestion_dir = (
        book_root
        / "ingestion"
    )

    source_dir.mkdir(
        parents=True,
        exist_ok=False,
    )

    parsed_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    ingestion_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    staged_pdf = (
        source_dir / pdf.name
    )

    print("[2/8] 创建 Shadow Book 目录")

    shutil.copy2(
        pdf,
        staged_pdf,
    )

    staged_digest = sha256_file(
        staged_pdf
    )

    if staged_digest != digest:
        raise RuntimeError(
            "复制后的 PDF SHA256 不一致"
        )

    print("      root =", book_root)

    print("[3/8] 检查 MinerU API")

    provider = MinerUHTTPProvider(
        base_url=args.base_url,
        timeout=600,
        poll_interval=2.0,
    )

    health = provider.health()

    if health.get("status") != "ok":
        raise RuntimeError(
            "MinerU health check失败："
            + json.dumps(
                health,
                ensure_ascii=False,
            )
        )

    print(
        "      MinerU =",
        health.get("version"),
    )

    print(
        "[4/8] 调用 MinerU "
        f"{args.tier}"
    )

    try:
        metadata = provider.parse(
            staged_pdf,
            parsed_dir,
            tier=args.tier,
            ocr_mode=args.ocr_mode,
            page_range="all",
            output_formats=[
                "markdown",
                "middle_json",
                "structured_content",
                "zip",
            ],
            max_wait_seconds=7200,
        )

    except Exception as exc:

        failure = {
            "schema_version":
                "localmm-rag.ingestion-failure.v1",
            "book_id": book_id,
            "title": title,
            "failed_at": utc_now(),
            "error_type":
                type(exc).__name__,
            "error": str(exc),
        }

        write_json(
            ingestion_dir
            / "failure.json",
            failure,
        )

        print()
        print(
            "Shadow目录已保留用于诊断："
        )
        print(book_root)

        raise

    print("[5/8] 校验 MinerU 输出")

    outputs = metadata.get(
        "outputs",
        {}
    )

    required = {
        "markdown",
        "middle_json",
        "structured_content",
        "zip",
    }

    missing = (
        required
        - set(outputs)
    )

    if missing:
        raise RuntimeError(
            "MinerU缺少必要输出："
            + ", ".join(
                sorted(missing)
            )
        )

    output_paths = {}

    for fmt in sorted(required):

        path = Path(
            outputs[fmt]["path"]
        )

        if not path.is_file():
            raise RuntimeError(
                f"输出文件不存在：{path}"
            )

        if path.stat().st_size <= 0:
            raise RuntimeError(
                f"输出文件为空：{path}"
            )

        output_paths[fmt] = path

    markdown_text = (
        output_paths["markdown"]
        .read_text(
            encoding="utf-8-sig",
            errors="replace",
        )
    )

    if not markdown_text.strip():
        raise RuntimeError(
            "Markdown内容为空"
        )

    validate_json(
        output_paths["middle_json"]
    )

    validate_json(
        output_paths[
            "structured_content"
        ]
    )

    print(
        "      markdown chars =",
        len(markdown_text),
    )

    print("[6/8] 安全解压 MinerU ZIP")

    extracted_members = (
        safe_extract_zip(
            output_paths["zip"],
            unpacked_dir,
        )
    )

    print(
        "      ZIP members =",
        extracted_members,
    )

    print("[7/8] 生成 Ingestion Manifest")

    job = metadata.get(
        "job",
        {}
    )

    job_files = (
        job.get("files")
        or []
    )

    parse_info = {}

    if job_files:
        parse_info = (
            job_files[0].get("parse")
            or {}
        )

    manifest_outputs = {}

    for fmt, path in (
        output_paths.items()
    ):
        manifest_outputs[fmt] = {
            "path": relative_to_root(
                path,
                book_root,
            ),
            "bytes":
                path.stat().st_size,
            "sha256":
                sha256_file(path),
        }

    manifest = {
        "schema_version":
            "localmm-rag.ingestion.v1",
        "book_id": book_id,
        "title": title,
        "state": "staged",
        "registered": False,
        "created_at": utc_now(),
        "source": {
            "original_path":
                str(pdf),
            "staged_path":
                relative_to_root(
                    staged_pdf,
                    book_root,
                ),
            "filename":
                pdf.name,
            "bytes":
                source_bytes,
            "sha256":
                digest,
            "pages":
                page_count,
            "mime_type":
                "application/pdf",
        },
        "parser": {
            "provider":
                metadata.get(
                    "provider"
                ),
            "base_url":
                args.base_url,
            "mineru_version":
                health.get("version"),
            "tier":
                args.tier,
            "ocr_mode":
                args.ocr_mode,
            "job_id":
                metadata.get("job_id"),
            "upload_id":
                metadata.get(
                    "upload_id"
                ),
            "file_id":
                metadata.get("file_id"),
            "job_status":
                job.get("status"),
            "wall_seconds":
                metadata.get(
                    "wall_seconds"
                ),
            "parser_version":
                parse_info.get(
                    "parser_version"
                ),
            "model_used":
                parse_info.get(
                    "model_used"
                ),
            "duration_ms":
                parse_info.get(
                    "duration_ms"
                ),
        },
        "outputs":
            manifest_outputs,
        "unpacked": {
            "path":
                relative_to_root(
                    unpacked_dir,
                    book_root,
                ),
            "members":
                extracted_members,
        },
        "validation": {
            "source_sha256_copy_match":
                True,
            "markdown_nonempty":
                True,
            "middle_json_valid":
                True,
            "structured_content_valid":
                True,
            "zip_safe_extract":
                True,
        },
    }

    manifest_path = (
        ingestion_dir
        / "manifest.json"
    )

    write_json(
        manifest_path,
        manifest,
    )

    candidate = {
        "schema_version":
            "localmm-rag.book-candidate.v1",
        "book_id": book_id,
        "title": title,
        "state": "staged",
        "registered": False,
        "source": {
            "path":
                relative_to_root(
                    staged_pdf,
                    book_root,
                ),
            "sha256":
                digest,
            "pages":
                page_count,
        },
        "ingestion": {
            "manifest":
                "ingestion/manifest.json",
            "parser":
                "mineru4",
            "tier":
                args.tier,
        },
    }

    candidate_path = (
        book_root
        / "book_candidate.json"
    )

    write_json(
        candidate_path,
        candidate,
    )

    print("[8/8] 生成 Shadow Report")

    report_lines = [
        "LocalMM-RAG Shadow Ingestion Report",
        "=" * 60,
        f"book_id: {book_id}",
        f"title: {title}",
        f"source: {staged_pdf}",
        f"pages: {page_count}",
        f"source_sha256: {digest}",
        f"mineru_version: {health.get('version')}",
        f"tier: {args.tier}",
        f"ocr_mode: {args.ocr_mode}",
        f"job_status: {job.get('status')}",
        f"wall_seconds: {metadata.get('wall_seconds')}",
        f"zip_members: {extracted_members}",
        "",
        "Registry modified: NO",
        "Existing books modified: NO",
        "",
        "RESULT: PASS",
    ]

    report_path = (
        ingestion_dir
        / "report.txt"
    )

    report_path.write_text(
        "\n".join(report_lines),
        encoding="utf-8-sig",
    )

    print()
    print(
        "===== Shadow Ingestion PASS ====="
    )
    print("Book root:")
    print(book_root)
    print()
    print("Manifest:")
    print(manifest_path)
    print()
    print(
        "Registry modified: NO"
    )
    print(
        "Existing books modified: NO"
    )


if __name__ == "__main__":
    main()
