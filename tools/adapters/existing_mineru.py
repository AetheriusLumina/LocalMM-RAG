from __future__ import annotations

import json
from pathlib import Path

from .base import ParserAdapter, ParsedSegment


class ExistingMinerUAdapter(ParserAdapter):
    """
    读取已经存在的 MinerU 解析目录。

    支持 LocalMM-RAG 当前标准：
    segment/
      *_origin.pdf
      MinerU_markdown_*.md 或 full.md
      layout.json
      images/
    """

    adapter_id = "existing_mineru"

    def can_handle(self, source: Path) -> bool:
        source = Path(source)

        return (
            source.is_dir()
            and (source / "layout.json").is_file()
            and (source / "images").is_dir()
        )

    def inspect(
        self,
        source: Path,
        *,
        segment_id: str | None = None
    ) -> list[ParsedSegment]:

        source = Path(source).resolve()

        if not self.can_handle(source):
            raise ValueError(
                f"不是可识别的 MinerU 目录：{source}"
            )

        layout_path = source / "layout.json"

        data = json.loads(
            layout_path.read_text(
                encoding="utf-8-sig"
            )
        )

        pages = data.get("pdf_info")

        if not isinstance(pages, list):
            raise ValueError(
                f"layout.json 缺少有效 pdf_info：{source}"
            )

        page_indices = [
            page.get("page_idx")
            for page in pages
        ]

        expected = list(range(len(pages)))

        if page_indices != expected:
            raise ValueError(
                f"page_idx 不连续：{source}"
            )

        pdf_candidates = sorted(
            source.glob("*_origin.pdf")
        )

        if not pdf_candidates:
            pdf_candidates = sorted(
                source.glob("*.pdf")
            )

        if len(pdf_candidates) != 1:
            raise ValueError(
                f"无法唯一确定 PDF：{source}"
            )

        mineru_md = sorted(
            source.glob("MinerU_markdown_*.md")
        )

        if len(mineru_md) == 1:
            markdown = mineru_md[0]

        elif (source / "full.md").is_file():
            markdown = source / "full.md"

        else:
            raise ValueError(
                f"无法唯一确定 Markdown：{source}"
            )

        images = source / "images"

        image_count = sum(
            p.is_file()
            for p in images.rglob("*")
        )

        parser_version = data.get(
            "_version_name"
        )

        sid = segment_id or source.name

        return [
            ParsedSegment(
                segment_id=sid,
                root=source,
                pdf=pdf_candidates[0],
                markdown=markdown,
                layout=layout_path,
                images=images,
                page_count=len(pages),
                image_count=image_count,
                parser_name="MinerU",
                parser_version=(
                    str(parser_version)
                    if parser_version
                    else None
                )
            )
        ]
