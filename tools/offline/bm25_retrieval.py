from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from pathlib import Path

import jieba
from rank_bm25 import BM25Okapi


TOKENIZER_VERSION = "jieba-han-bigram-v1"


def read_jsonl(path):
    records = []
    with path.open("r", encoding="utf-8-sig") as f:
        for number, line in enumerate(f, 1):
            if line.strip():
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise ValueError(
                        f"Invalid JSON object at line {number}"
                    )
                records.append(value)
    return records


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(1048576), b""):
            digest.update(part)
    return digest.hexdigest()


def tokenize(text):
    text = unicodedata.normalize(
        "NFKC", str(text or "")
    ).lower()

    result = []

    for word in jieba.cut(text, cut_all=False):
        for term in re.findall(
            r"[\u4e00-\u9fff]+|[a-z0-9]+", word
        ):
            if len(term) >= 2 or term.isdigit():
                result.append(term)

    for match in re.finditer(
        r"[\u4e00-\u9fff]+", text
    ):
        segment = match.group()
        result.extend(
            segment[i:i + 2]
            for i in range(len(segment) - 1)
        )

    return result


def searchable_text(chunk):
    parts = [
        str(chunk.get("semantic_text") or chunk.get("text") or "")
    ]

    for key in (
        "heading_path",
        "captions",
        "figure_ids",
        "table_ids",
    ):
        parts.extend(
            str(item)
            for item in (chunk.get(key) or [])
        )

    return "\n".join(parts)


def get_paths(root):
    corpus = root / "corpus"
    return (
        corpus / "chunks.jsonl",
        corpus / "bm25_index.jsonl",
        corpus / "bm25_manifest.json",
    )


def build(root):
    source, index, manifest_path = get_paths(root)

    if index.exists() or manifest_path.exists():
        raise SystemExit(
            "BM25索引已存在，停止以避免覆盖。"
        )

    if not source.is_file():
        raise SystemExit(f"语料文件不存在：{source}")

    chunks = read_jsonl(source)

    records = []
    seen = set()
    excluded = 0

    for chunk in chunks:
        if not chunk.get("text_searchable"):
            excluded += 1
            continue

        chunk_id = chunk["chunk_id"]

        if chunk_id in seen:
            raise RuntimeError(
                f"Duplicate chunk ID: {chunk_id}"
            )

        seen.add(chunk_id)

        tokens = tokenize(searchable_text(chunk))

        if not tokens:
            excluded += 1
            continue

        records.append({
            "chunk_id": chunk_id,
            "tokens": tokens,
        })

    if not records:
        raise RuntimeError("没有可索引的文本Chunk")

    with index.open("x", encoding="utf-8") as f:
        for record in records:
            f.write(
                json.dumps(record, ensure_ascii=False)
                + "\n"
            )

    manifest = {
        "schema_version": "localmm-rag.bm25.v1",
        "tokenizer": TOKENIZER_VERSION,
        "source_sha256": sha256_file(source),
        "total_chunks": len(chunks),
        "indexed_chunks": len(records),
        "excluded_chunks": excluded,
        "k1": 1.5,
        "b": 0.75,
    }

    manifest_path.write_text(
        json.dumps(
            manifest,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print("===== BM25 INDEX BUILD =====")
    print("Total chunks    :", len(chunks))
    print("Indexed chunks  :", len(records))
    print("Excluded chunks :", excluded)
    print("Tokenizer       :", TOKENIZER_VERSION)
    print("Index           :", index)
    print("Manifest        :", manifest_path)
    print("RESULT: PASS — BM25 index built")


def search(root, query, top_k):
    source, index, manifest_path = get_paths(root)

    if not index.is_file() or not manifest_path.is_file():
        raise SystemExit("尚未建立BM25索引")

    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8")
    )

    if sha256_file(source) != manifest["source_sha256"]:
        raise SystemExit("语料已发生变化，需要重建索引")

    if manifest["tokenizer"] != TOKENIZER_VERSION:
        raise SystemExit("分词器版本不一致")

    chunks = {
        c["chunk_id"]: c
        for c in read_jsonl(source)
    }

    records = read_jsonl(index)

    if len(records) != manifest["indexed_chunks"]:
        raise RuntimeError("索引数量与清单不一致")

    bm25 = BM25Okapi(
        [record["tokens"] for record in records],
        k1=manifest["k1"],
        b=manifest["b"],
    )

    query_tokens = tokenize(query)

    if not query_tokens:
        raise SystemExit("查询没有有效分词")

    scores = bm25.get_scores(query_tokens)

    ranking = sorted(
        range(len(records)),
        key=lambda i: float(scores[i]),
        reverse=True,
    )

    print("===== LocalMM-RAG BM25 Search =====")
    print("Query :", query)
    print("Tokens:", query_tokens)
    print()

    shown = 0

    for i in ranking:
        score = float(scores[i])

        if score <= 0:
            break

        chunk_id = records[i]["chunk_id"]
        chunk = chunks[chunk_id]

        shown += 1

        print(f"#{shown} | BM25={score:.4f}")
        print("Chunk  :", chunk_id)
        print("Type   :", chunk["content_type"])
        print(
            "PDF页  :",
            chunk["pdf_page_start"],
            "-",
            chunk["pdf_page_end"],
        )
        print(
            "章节   :",
            " > ".join(chunk.get("heading_path") or []),
        )
        print(
            "Images :",
            len(chunk.get("image_paths") or []),
        )
        print(
            "Text   :",
            str(
                chunk.get("semantic_text")
                or chunk.get("text")
                or ""
            ).replace("\n", " ")[:350],
        )
        print()

        if shown >= top_k:
            break

    print("Returned:", shown)


def main():
    parser = argparse.ArgumentParser(
        description="LocalMM-RAG local BM25 retrieval"
    )

    sub = parser.add_subparsers(
        dest="command", required=True
    )

    for command in ("index", "search"):
        p = sub.add_parser(command)
        p.add_argument("--book-root", required=True)

        if command == "search":
            p.add_argument("--query", required=True)
            p.add_argument("--top-k", type=int, default=5)

    args = parser.parse_args()
    root = Path(args.book_root).resolve()

    if args.command == "index":
        build(root)
    else:
        if args.top_k < 1:
            raise SystemExit("--top-k必须大于0")
        search(root, args.query, args.top_k)


if __name__ == "__main__":
    main()
