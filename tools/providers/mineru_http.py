from __future__ import annotations

import hashlib
import json
import mimetypes
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


TERMINAL_STATES = {
    "completed",
    "partial",
    "failed",
    "canceled",
}


class MinerUHTTPError(RuntimeError):
    pass


class MinerUHTTPProvider:
    """
    LocalMM-RAG MinerU 4.x HTTP Provider.

    实现：
    PDF
      -> Create Upload
      -> PUT bytes
      -> Complete Upload
      -> file_id
      -> Create Parse Job
      -> Poll Job
      -> Download Outputs
    """

    provider_id = "mineru_http_v1"

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        timeout: int = 600,
        poll_interval: float = 2.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.poll_interval = poll_interval

    # --------------------------------------------------
    # HTTP helpers
    # --------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body=None,
        binary_body: bytes | None = None,
        content_type: str | None = None,
    ):
        url = self.base_url + path

        headers = {
            "Accept": "application/json",
        }

        data = None

        if json_body is not None:
            data = json.dumps(
                json_body,
                ensure_ascii=False,
            ).encode("utf-8")

            headers["Content-Type"] = "application/json"

        elif binary_body is not None:
            data = binary_body
            headers["Content-Type"] = (
                content_type or
                "application/octet-stream"
            )

        req = Request(
            url,
            data=data,
            headers=headers,
            method=method,
        )

        try:
            with urlopen(
                req,
                timeout=self.timeout,
            ) as response:

                raw = response.read()

                return {
                    "status": response.status,
                    "headers": dict(response.headers),
                    "body": raw,
                }

        except HTTPError as e:
            raw = e.read()

            try:
                detail = raw.decode("utf-8")
            except Exception:
                detail = repr(raw[:1000])

            raise MinerUHTTPError(
                f"{method} {path} -> HTTP {e.code}\n"
                f"{detail}"
            ) from e

        except URLError as e:
            raise MinerUHTTPError(
                f"无法连接 MinerU API：{url}\n{e}"
            ) from e

    def _json(self, method, path, **kwargs):
        response = self._request(
            method,
            path,
            **kwargs,
        )

        raw = response["body"]

        if not raw:
            return {}

        try:
            return json.loads(
                raw.decode("utf-8")
            )
        except Exception as e:
            raise MinerUHTTPError(
                f"{method} {path} 返回的不是有效JSON"
            ) from e

    # --------------------------------------------------
    # Health
    # --------------------------------------------------

    def health(self):
        return self._json(
            "GET",
            "/v1/health",
        )

    def tiers(self):
        return self._json(
            "GET",
            "/v1/tiers",
        )

    # --------------------------------------------------
    # Upload
    # --------------------------------------------------

    @staticmethod
    def sha256(path: Path) -> str:
        h = hashlib.sha256()

        with path.open("rb") as f:
            while True:
                chunk = f.read(1024 * 1024)

                if not chunk:
                    break

                h.update(chunk)

        return h.hexdigest()

    def create_upload(
        self,
        path: Path,
        sha256sum: str,
    ):
        mime = (
            mimetypes.guess_type(path.name)[0]
            or "application/pdf"
        )

        return self._json(
            "POST",
            "/v1/uploads",
            json_body={
                "filename": path.name,
                "bytes": path.stat().st_size,
                "mime_type": mime,
                "purpose": "parse",
                "sha256sum": sha256sum,
            },
        )

    def upload_content(
        self,
        upload_id: str,
        path: Path,
    ):
        # Benchmark文件很小，当前直接读取。
        # Generic ingestion阶段再改为真正流式上传。
        data = path.read_bytes()

        return self._request(
            "PUT",
            f"/v1/uploads/{upload_id}/content",
            binary_body=data,
            content_type="application/octet-stream",
        )

    def complete_upload(
        self,
        upload_id: str,
        sha256sum: str,
    ):
        return self._json(
            "POST",
            f"/v1/uploads/{upload_id}/complete",
            json_body={
                "sha256sum": sha256sum,
            },
        )

    @staticmethod
    def _extract_file_id(obj):
        """
        对 UploadResponse 做容错解析。
        优先读取 file.id。
        """

        if isinstance(obj, dict):

            file_obj = obj.get("file")

            if isinstance(file_obj, dict):
                value = file_obj.get("id")

                if (
                    isinstance(value, str)
                    and value.startswith("file")
                ):
                    return value

            value = obj.get("file_id")

            if isinstance(value, str):
                return value

            value = obj.get("id")

            if (
                isinstance(value, str)
                and value.startswith("file-")
            ):
                return value

            for v in obj.values():
                found = (
                    MinerUHTTPProvider
                    ._extract_file_id(v)
                )

                if found:
                    return found

        elif isinstance(obj, list):

            for item in obj:
                found = (
                    MinerUHTTPProvider
                    ._extract_file_id(item)
                )

                if found:
                    return found

        return None

    # --------------------------------------------------
    # Parse jobs
    # --------------------------------------------------

    def create_job(
        self,
        file_id: str,
        *,
        tier: str = "standard",
        ocr_mode: str = "auto",
        output_formats=None,
        page_range: str = "all",
    ):

        if output_formats is None:
            output_formats = [
                "markdown",
                "middle_json",
                "structured_content",
                "zip",
            ]

        payload = {
            "files": [
                {
                    "source": {
                        "type": "file_id",
                        "file_id": file_id,
                    },
                    "page_range": page_range,
                }
            ],
            "tier": tier,
            "ocr_mode": ocr_mode,
            "output_formats": output_formats,
        }

        return self._json(
            "POST",
            "/v1/parse/jobs",
            json_body=payload,
        )

    def get_job(self, job_id: str):
        return self._json(
            "GET",
            f"/v1/parse/jobs/{job_id}",
        )

    def wait_for_job(
        self,
        job_id: str,
        *,
        max_wait_seconds: int = 3600,
        verbose: bool = True,
    ):
        start = time.perf_counter()
        last_status = None

        while True:

            job = self.get_job(job_id)

            status = job.get("status")

            elapsed = (
                time.perf_counter() - start
            )

            if verbose and status != last_status:
                print(
                    f"[MinerU] status={status}"
                    f" | elapsed={elapsed:.1f}s"
                )

            last_status = status

            if status in TERMINAL_STATES:
                return job

            if elapsed > max_wait_seconds:
                raise TimeoutError(
                    f"MinerU任务超过"
                    f"{max_wait_seconds}秒"
                )

            time.sleep(self.poll_interval)

    # --------------------------------------------------
    # Outputs
    # --------------------------------------------------

    def download_file(
        self,
        file_id: str,
    ) -> bytes:

        result = self._request(
            "GET",
            f"/v1/files/{file_id}/content",
        )

        return result["body"]

    @staticmethod
    def suffix_for_format(fmt: str) -> str:

        mapping = {
            "markdown": ".md",
            "middle_json": ".middle.json",
            "structured_content": ".structured.json",
            "html": ".html",
            "latex": ".tex",
            "docx": ".docx",
            "zip": ".zip",
        }

        return mapping.get(
            fmt,
            "." + fmt,
        )

    def save_outputs(
        self,
        job: dict,
        output_dir: Path,
    ):
        output_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        saved = {}

        files = job.get("files") or []

        if not files:
            raise MinerUHTTPError(
                "解析任务没有返回 files"
            )

        for file_index, result in enumerate(
            files,
            start=1,
        ):

            outputs = (
                result.get("output_files")
                or {}
            )

            prefix = (
                Path(result.get("name") or
                     f"file_{file_index}")
                .stem
            )

            for fmt, info in outputs.items():

                if not isinstance(info, dict):
                    continue

                file_id = info.get("file_id")

                if not file_id:
                    continue

                data = self.download_file(
                    file_id
                )

                suffix = self.suffix_for_format(
                    fmt
                )

                path = (
                    output_dir
                    / f"{prefix}{suffix}"
                )

                path.write_bytes(data)

                saved[fmt] = {
                    "path": str(path),
                    "file_id": file_id,
                    "bytes": len(data),
                }

        return saved

    # --------------------------------------------------
    # High-level parse
    # --------------------------------------------------

    def parse(
        self,
        pdf_path,
        output_dir,
        *,
        tier="standard",
        ocr_mode="auto",
        page_range="all",
        output_formats=None,
        max_wait_seconds=3600,
    ):

        pdf_path = Path(pdf_path).resolve()
        output_dir = Path(output_dir).resolve()

        if not pdf_path.is_file():
            raise FileNotFoundError(pdf_path)

        overall_start = time.perf_counter()

        digest = self.sha256(pdf_path)

        print("[1/6] 创建上传")
        upload = self.create_upload(
            pdf_path,
            digest,
        )

        upload_id = upload["id"]
        upload_status = upload.get("status")

        print("      upload_id =", upload_id)
        print("      status    =", upload_status)

        file_id = self._extract_file_id(upload)

        # MinerU 会根据 SHA256 对已经存在的文件进行去重。
        # 如果 Create Upload 直接返回 completed，则无需再次 PUT。
        if upload_status == "completed":

            print("[2/6] PDF已存在，跳过重复上传")
            print("[3/6] 已完成上传，无需再次Complete")

            if not file_id:
                upload_state = self._json(
                    "GET",
                    f"/v1/uploads/{upload_id}",
                )

                file_id = self._extract_file_id(
                    upload_state
                )

        elif upload_status == "pending":

            print("[2/6] 上传PDF")

            try:
                self.upload_content(
                    upload_id,
                    pdf_path,
                )

            except MinerUHTTPError as e:

                # 防止极少数情况下上传状态在检查后发生变化。
                if (
                    "upload_already_terminal"
                    not in str(e)
                ):
                    raise

                print(
                    "      MinerU已将该上传标记为完成，"
                    "继续读取file_id"
                )

            upload_state = self._json(
                "GET",
                f"/v1/uploads/{upload_id}",
            )

            file_id = self._extract_file_id(
                upload_state
            )

            if (
                upload_state.get("status")
                != "completed"
            ):

                print("[3/6] 完成上传")

                complete = self.complete_upload(
                    upload_id,
                    digest,
                )

                file_id = (
                    self._extract_file_id(complete)
                    or file_id
                )

                if not file_id:
                    upload_state = self._json(
                        "GET",
                        f"/v1/uploads/{upload_id}",
                    )

                    file_id = self._extract_file_id(
                        upload_state
                    )

            else:
                print(
                    "[3/6] MinerU已自动完成上传，"
                    "跳过Complete"
                )

        else:
            raise MinerUHTTPError(
                "Create Upload返回异常状态："
                f"{upload_status}\n"
                + json.dumps(
                    upload,
                    ensure_ascii=False,
                    indent=2,
                )
            )

        if not file_id:
            raise MinerUHTTPError(
                "上传阶段完成，但无法获得file_id。\n"
                + json.dumps(
                    upload,
                    ensure_ascii=False,
                    indent=2,
                )
            )

        print("      file_id   =", file_id)

        print("[4/6] 创建解析任务")
        job = self.create_job(
            file_id,
            tier=tier,
            ocr_mode=ocr_mode,
            output_formats=output_formats,
            page_range=page_range,
        )

        job_id = job["job_id"]

        print("      job_id    =", job_id)
        print("      tier      =", tier)

        print("[5/6] 等待GPU解析")
        final_job = self.wait_for_job(
            job_id,
            max_wait_seconds=max_wait_seconds,
        )

        if final_job["status"] not in {
            "completed",
            "partial",
        }:
            raise MinerUHTTPError(
                "MinerU解析失败：\n"
                + json.dumps(
                    final_job,
                    ensure_ascii=False,
                    indent=2,
                )
            )

        print("[6/6] 下载解析结果")

        saved = self.save_outputs(
            final_job,
            output_dir,
        )

        overall_seconds = (
            time.perf_counter()
            - overall_start
        )

        metadata = {
            "provider": self.provider_id,
            "base_url": self.base_url,
            "source_pdf": str(pdf_path),
            "source_bytes": pdf_path.stat().st_size,
            "sha256": digest,
            "upload_id": upload_id,
            "file_id": file_id,
            "job_id": job_id,
            "tier": tier,
            "ocr_mode": ocr_mode,
            "page_range": page_range,
            "wall_seconds": overall_seconds,
            "job": final_job,
            "outputs": saved,
        }

        metadata_path = (
            output_dir /
            "benchmark_metadata.json"
        )

        metadata_path.write_text(
            json.dumps(
                metadata,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        return metadata
