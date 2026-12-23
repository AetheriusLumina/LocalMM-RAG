from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import time
from pathlib import Path


HERE = Path(__file__).resolve().parent

INGESTER = (
    HERE
    / "ingest_book_batched.py"
)


def load_manifest(
    path: Path,
):

    if not path.is_file():
        return None

    return json.loads(
        path.read_text(
            encoding="utf-8-sig"
        )
    )


def manifest_progress(
    path: Path,
):

    data = load_manifest(
        path
    )

    if data is None:

        return {
            "status": "not_started",
            "completed": 0,
            "total": 0,
        }

    batches = (
        data.get("batches")
        or []
    )

    completed = sum(
        item.get("status")
        == "completed"
        for item in batches
    )

    return {
        "status":
            data.get(
                "status",
                "unknown",
            ),

        "completed":
            completed,

        "total":
            len(batches),
    }


def wait_for_container(
    container: str,
    *,
    timeout: int,
):

    deadline = (
        time.monotonic()
        + timeout
    )

    while (
        time.monotonic()
        < deadline
    ):

        result = subprocess.run(
            [
                "docker",
                "inspect",
                "-f",
                "{{.State.Running}}",
                container,
            ],
            capture_output=True,
            text=True,
        )

        if (
            result.returncode == 0
            and result.stdout.strip()
            == "true"
        ):
            return

        time.sleep(1)

    raise RuntimeError(
        "等待容器启动超时："
        f"{container}"
    )


def wait_for_port(
    host: str,
    port: int,
    *,
    timeout: int,
):

    deadline = (
        time.monotonic()
        + timeout
    )

    while (
        time.monotonic()
        < deadline
    ):

        try:

            with socket.create_connection(
                (host, port),
                timeout=2,
            ):
                return

        except OSError:
            time.sleep(1)

    raise RuntimeError(
        "等待 MinerU HTTP 端口超时："
        f"{host}:{port}"
    )


def recycle_mineru(
    container: str,
    *,
    host: str,
    port: int,
    startup_timeout: int,
    warmup_seconds: int,
):

    print()
    print(
        "=" * 78
    )

    print(
        "===== AUTO RECYCLE MINERU ====="
    )

    print()

    subprocess.run(
        [
            "docker",
            "restart",
            container,
        ],
        check=True,
    )

    wait_for_container(
        container,
        timeout=startup_timeout,
    )

    wait_for_port(
        host,
        port,
        timeout=startup_timeout,
    )

    if warmup_seconds > 0:

        print(
            "MinerU HTTP已响应，"
            f"额外等待 {warmup_seconds}s 初始化"
        )

        time.sleep(
            warmup_seconds
        )

    print(
        "MinerU recycle complete."
    )


def show_memory(
    container: str,
):

    print()
    print(
        "----- MinerU resource snapshot -----"
    )

    subprocess.run(
        [
            "docker",
            "stats",
            "--no-stream",
            "--format",
            (
                "table "
                "{{.Name}}\t"
                "{{.MemUsage}}\t"
                "{{.MemPerc}}\t"
                "{{.CPUPerc}}"
            ),
            container,
        ],
        check=False,
    )


def run_ingestion_cycle(
    *,
    pdf: Path,
    book_id: str,
    title: str,
    workspace: Path,
    base_url: str,
    tier: str,
    core_pages: int,
    overlap: int,
    batches_per_cycle: int,
    max_wait_seconds: int,
):

    cmd = [
        sys.executable,
        str(INGESTER),

        "--pdf",
        str(pdf),

        "--book-id",
        book_id,

        "--title",
        title,

        "--workspace",
        str(workspace),

        "--base-url",
        base_url,

        "--tier",
        tier,

        "--core-pages",
        str(core_pages),

        "--overlap",
        str(overlap),

        "--max-wait-seconds",
        str(max_wait_seconds),

        "--max-new-batches",
        str(batches_per_cycle),
    ]

    print()
    print(
        "=" * 78
    )

    print(
        "===== AUTO INGESTION CYCLE ====="
    )

    print()

    return subprocess.run(
        cmd
    ).returncode


def main():

    parser = argparse.ArgumentParser(
        description=(
            "Automatic supervisor for "
            "LocalMM-RAG long-document ingestion."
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
        "--batches-per-cycle",
        type=int,
        default=2,
    )

    parser.add_argument(
        "--container",
        default="localmm-mineru-api",
    )

    parser.add_argument(
        "--startup-timeout",
        type=int,
        default=120,
    )

    parser.add_argument(
        "--warmup-seconds",
        type=int,
        default=5,
    )

    parser.add_argument(
        "--max-wait-seconds",
        type=int,
        default=3600,
    )

    parser.add_argument(
        "--max-cycle-retries",
        type=int,
        default=1,
    )

    args = parser.parse_args()

    pdf = Path(
        args.pdf
    ).resolve()

    workspace = Path(
        args.workspace
    ).resolve()

    if not pdf.is_file():

        raise SystemExit(
            f"PDF不存在：{pdf}"
        )

    if (
        args.batches_per_cycle
        <= 0
    ):

        raise SystemExit(
            "batches-per-cycle 必须 > 0"
        )

    if (
        args.max_cycle_retries
        < 0
    ):

        raise SystemExit(
            "max-cycle-retries 必须 >= 0"
        )

    manifest_path = (
        workspace
        / "staging"
        / "books"
        / args.book_id
        / "ingestion"
        / "batched_manifest.json"
    )

    try:

        host_port = (
            args.base_url
            .split("://", 1)[-1]
            .split("/", 1)[0]
        )

        host, port_text = (
            host_port.split(
                ":",
                1,
            )
        )

        port = int(
            port_text
        )

    except Exception:

        raise SystemExit(
            "base-url 当前应使用类似："
            "http://127.0.0.1:8000"
        )

    print(
        "===== LocalMM-RAG Auto Ingestion Supervisor ====="
    )

    print()

    print(
        "PDF               :",
        pdf,
    )

    print(
        "Book ID           :",
        args.book_id,
    )

    print(
        "Core pages        :",
        args.core_pages,
    )

    print(
        "Overlap           :",
        args.overlap,
    )

    print(
        "Batches / cycle   :",
        args.batches_per_cycle,
    )

    print(
        "MinerU container  :",
        args.container,
    )

    print()

    initial = manifest_progress(
        manifest_path
    )

    if (
        initial["total"] > 0
        and initial["completed"]
        == initial["total"]
    ):

        print(
            "所有 Batch 已完成。"
        )

        print(
            "RESULT: PASS — Nothing to resume"
        )

        return

    # 每次 Supervisor 启动都先回收一次 MinerU，
    # 避免继承上一次解析留下的大量内存。
    recycle_mineru(
        args.container,
        host=host,
        port=port,
        startup_timeout=
            args.startup_timeout,
        warmup_seconds=
            args.warmup_seconds,
    )

    cycle = 0

    last_completed = (
        initial["completed"]
    )

    while True:

        cycle += 1

        before = manifest_progress(
            manifest_path
        )

        print()
        print(
            "=" * 78
        )

        print(
            f"SUPERVISOR CYCLE {cycle}"
        )

        print(
            "Before:",
            (
                f"{before['completed']}/"
                f"{before['total']}"
            ),
            "| status =",
            before["status"],
        )

        success = False

        for retry in range(
            args.max_cycle_retries
            + 1
        ):

            if retry > 0:

                print()
                print(
                    "上一次 cycle 执行失败，"
                    "自动回收 MinerU 后重试。"
                )

                recycle_mineru(
                    args.container,
                    host=host,
                    port=port,
                    startup_timeout=
                        args.startup_timeout,
                    warmup_seconds=
                        args.warmup_seconds,
                )

            code = run_ingestion_cycle(
                pdf=pdf,
                book_id=
                    args.book_id,
                title=
                    args.title,
                workspace=
                    workspace,
                base_url=
                    args.base_url,
                tier=
                    args.tier,
                core_pages=
                    args.core_pages,
                overlap=
                    args.overlap,
                batches_per_cycle=
                    args.batches_per_cycle,
                max_wait_seconds=
                    args.max_wait_seconds,
            )

            if code == 0:

                success = True
                break

            print(
                "Cycle subprocess返回错误码：",
                code,
            )

        if not success:

            raise RuntimeError(
                "自动重试后仍无法完成本轮。"
                "Checkpoint 已保留，"
                "下次重新运行 Supervisor "
                "会继续恢复。"
            )

        after = manifest_progress(
            manifest_path
        )

        show_memory(
            args.container
        )

        print()
        print(
            "After :",
            (
                f"{after['completed']}/"
                f"{after['total']}"
            ),
            "| status =",
            after["status"],
        )

        if (
            after["total"] > 0
            and after["completed"]
            == after["total"]
        ):

            print()
            print(
                "=" * 78
            )

            print(
                "===== AUTO INGESTION COMPLETE ====="
            )

            print()

            print(
                "Completed:",
                (
                    f"{after['completed']}/"
                    f"{after['total']}"
                ),
            )

            print()

            print(
                "RESULT: PASS — "
                "Automatic resumable ingestion"
            )

            return

        if (
            after["completed"]
            <= last_completed
        ):

            raise RuntimeError(
                "本轮没有新增 completed Batch，"
                "为防止无限循环自动停止。"
            )

        last_completed = (
            after["completed"]
        )

        # 只有一个 cycle 完整结束并且 checkpoint
        # 已经持久化后，才会执行 recycle。
        recycle_mineru(
            args.container,
            host=host,
            port=port,
            startup_timeout=
                args.startup_timeout,
            warmup_seconds=
                args.warmup_seconds,
        )


if __name__ == "__main__":
    main()
