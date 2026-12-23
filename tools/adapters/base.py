from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from abc import ABC, abstractmethod
from typing import Any


@dataclass(frozen=True)
class ParsedSegment:
    segment_id: str
    root: Path
    pdf: Path
    markdown: Path
    layout: Path
    images: Path
    page_count: int
    image_count: int
    parser_name: str
    parser_version: str | None


class ParserAdapter(ABC):
    """
    LocalMM-RAG 文档解析适配器统一接口。

    Adapter 只负责把不同来源转换成统一 ParsedSegment 描述。
    它不负责生成 RAG Chunk，也不负责模型推理。
    """

    adapter_id: str

    @abstractmethod
    def inspect(self, source: Path, **kwargs: Any) -> list[ParsedSegment]:
        """
        读取已有解析结果，返回标准 ParsedSegment。
        只读，不修改源文件。
        """
        raise NotImplementedError

    @abstractmethod
    def can_handle(self, source: Path) -> bool:
        """
        判断该 Adapter 是否能够识别指定来源。
        """
        raise NotImplementedError
