from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .base import ParserAdapter, ParsedSegment


class MinerU4Adapter(ParserAdapter):
    """
    LocalMM-RAG MinerU 4.x 解析结果适配器。

    识别 MinerU 4 ZIP 解压后的标准结构：

        root/
          markdown.md
          middle_json.json
          model_output.json
          structured_content.json
          images/

    设计原则：

    - middle_json.json 作为 ParsedSegment.layout，
      因为它已经把 image/table/caption 与 image_path
      建立了结构化关联。
    - model_output.json 保留在 root 中作为 MinerU 原始
      模型输出，不丢弃。
    - structured_content.json 保留给后续语义规范化。
    - markdown.md 使用 ZIP 内的小型引用版，而不是
      API 返回的 Base64 巨型 Markdown。
    - Adapter 只做结构识别和标准化描述，
      不生成 Chunk、不修改解析结果。
    """

    adapter_id = "mineru4"

    REQUIRED_FILES = (
        "markdown.md",
        "middle_json.json",
        "model_output.json",
        "structured_content.json",
    )

    def can_handle(self, source: Path) -> bool:

        source = Path(source)

        if not source.is_dir():
            return False

        if not (source / "images").is_dir():
            return False

        return all(
            (source / name).is_file()
            for name in self.REQUIRED_FILES
        )

    @staticmethod
    def _load_json(path: Path) -> Any:

        return json.loads(
            path.read_text(
                encoding="utf-8-sig",
                errors="strict",
            )
        )

    @staticmethod
    def _find_book_root(
        source: Path,
    ) -> Path | None:

        # 标准 LocalMM-RAG staging / books 结构：
        #
        # book_root/
        #   source/
        #   parsed/
        #     mineru4_unpacked/
        #
        # 因此：
        # source.parent       -> parsed
        # source.parent.parent -> book_root

        candidate = (
            source.parent.parent
        )

        if (
            (candidate / "source").is_dir()
            and (candidate / "parsed").is_dir()
        ):
            return candidate

        return None

    def _resolve_pdf(
        self,
        source: Path,
        explicit_pdf: Path | None,
    ) -> Path:

        if explicit_pdf is not None:

            pdf = Path(
                explicit_pdf
            ).resolve()

            if not pdf.is_file():
                raise ValueError(
                    f"指定 PDF 不存在：{pdf}"
                )

            return pdf

        book_root = self._find_book_root(
            source
        )

        if book_root is None:
            raise ValueError(
                "无法自动确定原始 PDF。"
                "请通过 pdf=... 显式指定。"
            )

        candidates = sorted(
            (book_root / "source")
            .glob("*.pdf")
        )

        if len(candidates) != 1:
            raise ValueError(
                "无法唯一确定原始 PDF："
                f"{book_root / 'source'}"
            )

        return candidates[0].resolve()

    @staticmethod
    def _parser_version_from_manifest(
        source: Path,
    ) -> str | None:

        book_root = (
            source.parent.parent
        )

        manifest = (
            book_root
            / "ingestion"
            / "manifest.json"
        )

        if not manifest.is_file():
            return None

        try:
            data = json.loads(
                manifest.read_text(
                    encoding="utf-8-sig"
                )
            )
        except Exception:
            return None

        parser = data.get(
            "parser"
        )

        if not isinstance(parser, dict):
            return None

        value = (
            parser.get("parser_version")
            or parser.get("mineru_version")
        )

        if value is None:
            return None

        return str(value)

    @staticmethod
    def _validate_pages(
        middle: dict,
        source: Path,
    ) -> list:

        pages = middle.get(
            "pages"
        )

        if not isinstance(
            pages,
            list,
        ):
            raise ValueError(
                "middle_json.json 缺少有效 pages："
                f"{source}"
            )

        if not pages:
            raise ValueError(
                "middle_json.json pages 为空："
                f"{source}"
            )

        return pages

    @staticmethod
    def _validate_model_output(
        model: dict,
        expected_pages: int,
        source: Path,
    ) -> None:

        pages = model.get(
            "pages"
        )

        if not isinstance(
            pages,
            list,
        ):
            raise ValueError(
                "model_output.json 缺少有效 pages："
                f"{source}"
            )

        if len(pages) != expected_pages:
            raise ValueError(
                "middle_json 与 model_output "
                "页数不一致："
                f"{len(pages)} != {expected_pages}"
            )

    @staticmethod
    def _validate_structured(
        structured: dict,
        expected_pages: int,
        source: Path,
    ) -> None:

        pages = structured.get(
            "pages"
        )

        if not isinstance(
            pages,
            list,
        ):
            raise ValueError(
                "structured_content.json "
                "缺少有效 pages："
                f"{source}"
            )

        if len(pages) != expected_pages:
            raise ValueError(
                "middle_json 与 structured_content "
                "页数不一致："
                f"{len(pages)} != {expected_pages}"
            )

    def inspect(
        self,
        source: Path,
        *,
        segment_id: str | None = None,
        pdf: Path | None = None,
        **kwargs: Any,
    ) -> list[ParsedSegment]:

        source = Path(
            source
        ).resolve()

        if not self.can_handle(
            source
        ):
            raise ValueError(
                "不是可识别的 MinerU 4 "
                f"解析目录：{source}"
            )

        markdown = (
            source / "markdown.md"
        )

        middle_path = (
            source
            / "middle_json.json"
        )

        model_path = (
            source
            / "model_output.json"
        )

        structured_path = (
            source
            / "structured_content.json"
        )

        images = (
            source / "images"
        )

        middle = self._load_json(
            middle_path
        )

        model = self._load_json(
            model_path
        )

        structured = self._load_json(
            structured_path
        )

        pages = self._validate_pages(
            middle,
            source,
        )

        page_count = len(
            pages
        )

        self._validate_model_output(
            model,
            page_count,
            source,
        )

        self._validate_structured(
            structured,
            page_count,
            source,
        )

        image_files = [
            p
            for p in images.rglob("*")
            if p.is_file()
        ]

        image_count = len(
            image_files
        )

        if image_count == 0:
            raise ValueError(
                "MinerU 4 images 目录为空："
                f"{images}"
            )

        resolved_pdf = (
            self._resolve_pdf(
                source,
                pdf,
            )
        )

        parser_version = (
            self._parser_version_from_manifest(
                source
            )
        )

        sid = (
            segment_id
            or source.name
        )

        return [
            ParsedSegment(
                segment_id=sid,
                root=source,
                pdf=resolved_pdf,
                markdown=markdown,
                # middle_json 是 MinerU4 的
                # LocalMM-RAG canonical layout。
                layout=middle_path,
                images=images,
                page_count=page_count,
                image_count=image_count,
                parser_name="MinerU",
                parser_version=parser_version,
            )
        ]
