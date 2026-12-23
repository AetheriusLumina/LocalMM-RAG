#!/usr/bin/env python3
"""Read-only benchmark of existing LocalMM-RAG BM25, Dense, and RRF retrieval.

- Reuses bm25_retrieval.py's existing `search` command; never rebuilds BM25.
- Reads the provenance-checked BGE-M3 Dense .npz and manifest.
- Embeds only the supplied benchmark *questions*, never the corpus again.
- Writes a new JSON benchmark report without modifying source/indices.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib import request

import numpy as np

DEFAULT_BM25 = Path(__file__).with_name("bm25_retrieval.py")
CHUNK_LINE = re.compile(r"^\s*Chunk\s*:\s*(\S+)\s*$", re.MULTILINE)
SUFFIX = re.compile(r"_c(\d+)$")


def digest_file(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def json_read(path):
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def api_json(url, payload=None):
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="GET" if payload is None else "POST",
    )
    with request.urlopen(req, timeout=180) as response:
        return json.loads(response.read().decode("utf-8"))


def parse_bm25(stdout, valid_ids, depth):
    ids = CHUNK_LINE.findall(stdout)
    if not ids:
        raise RuntimeError("BM25 CLI output has no 'Chunk  :' lines; interface may have changed")
    if len(ids) > depth or len(ids) != len(set(ids)):
        raise RuntimeError(f"BM25 output has invalid ranking (count={len(ids)})")
    unknown = set(ids) - valid_ids
    if unknown:
        raise RuntimeError(f"BM25 returned unknown chunk_id(s): {sorted(unknown)[:3]}")
    return ids


def search_bm25(python, script, book_root, query, depth, valid_ids):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    start = time.perf_counter()
    finished = subprocess.run(
        [str(python), str(script), "search", "--book-root", str(book_root),
         "--query", query, "--top-k", str(depth)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, check=False, timeout=180,
    )
    seconds = time.perf_counter() - start
    if finished.returncode:
        raise RuntimeError(
            f"BM25 CLI failed (exit {finished.returncode}): "
            f"{(finished.stderr or finished.stdout)[-1600:]}"
        )
    return parse_bm25(finished.stdout, valid_ids, depth), seconds


def dense_rank(api, model, query, vectors, ids):
    start = time.perf_counter()
    result = api_json(api.rstrip("/") + "/api/embed", {
        "model": model, "input": [query], "truncate": False, "keep_alive": "2m"
    })
    emb = result.get("embeddings")
    if not isinstance(emb, list) or len(emb) != 1:
        raise RuntimeError("Ollama did not return one embedding for the query")
    q = np.asarray(emb[0], dtype=np.float32)
    if q.shape != (vectors.shape[1],) or not np.isfinite(q).all():
        raise RuntimeError(f"Bad Ollama query embedding shape/values: {q.shape}")
    norm = float(np.linalg.norm(q))
    if not np.isfinite(norm) or norm < 1e-8:
        raise RuntimeError("Ollama returned an invalid zero-norm embedding")
    scores = vectors @ (q / norm)
    # Stable tie-break (indexed corpus order); deterministic with saved .npz.
    order = np.argsort(-scores, kind="stable")
    return [ids[int(i)] for i in order], time.perf_counter() - start


def rrf_rank(bm25, dense, k=60):
    scores = {}
    for result in (bm25, dense):
        for rank, chunk_id in enumerate(result, 1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda ident: (-scores[ident], ident))


def metrics(order, relevant):
    hits = [i for i, cid in enumerate(order[:5], start=1) if cid in relevant]
    rank = hits[0] if hits else None
    return {"hit_at_1": int(rank == 1), "hit_at_5": int(rank is not None),
            "mrr_at_5": 1.0 / rank if rank is not None else 0.0,
            "first_relevant_rank_at_5": rank}


def full_first_relevant_rank(order, relevant):
    return next((i for i, cid in enumerate(order, 1) if cid in relevant), None)


def load_data(args):
    required = [args.benchmark, args.bm25, args.chunks,
                args.dense_dir / "dense_index.npz", args.dense_dir / "manifest.json"]
    for path in required:
        if not path.is_file():
            raise FileNotFoundError(path)
    bench = json_read(args.benchmark)
    manifest = json_read(args.dense_dir / "manifest.json")
    if bench.get("book_id") != args.book_root.name:
        raise RuntimeError("Benchmark book_id does not match book-root folder")
    questions = bench.get("questions")
    if not isinstance(questions, list) or not questions:
        raise RuntimeError("Benchmark has no questions")
    qids = [x.get("id") for x in questions]
    if len(qids) != len(set(qids)):
        raise RuntimeError("Duplicate benchmark question IDs")
    rows = []
    with args.chunks.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                rows.append(json.loads(line))
    all_ids = [r["chunk_id"] for r in rows]
    if len(all_ids) != len(set(all_ids)):
        raise RuntimeError("Duplicate chunk_id(s) in corpus")
    valid_ids = set(all_ids)
    numeric_lookup = {}
    for cid in all_ids:
        matched = SUFFIX.search(cid)
        if not matched:
            raise RuntimeError(f"Chunk ID lacks numeric suffix: {cid}")
        num = int(matched.group(1))
        if num in numeric_lookup:
            raise RuntimeError(f"Multiple chunk IDs with suffix {num}")
        numeric_lookup[num] = cid
    relevant_map = {}
    for q in questions:
        numbers = q.get("relevant_chunk_numbers")
        if not q.get("query") or not isinstance(numbers, list) or not numbers:
            raise RuntimeError(f"Bad benchmark question {q.get('id')}")
        missing = set(numbers) - numeric_lookup.keys()
        if missing:
            raise RuntimeError(f"Benchmark refers to nonexistent chunks {sorted(missing)}")
        relevant_map[q["id"]] = {numeric_lookup[n] for n in numbers}
    if digest_file(args.chunks) != manifest.get("source_sha256"):
        raise RuntimeError("Dense manifest source SHA does not match current chunks.jsonl")
    with np.load(args.dense_dir / "dense_index.npz", allow_pickle=False) as package:
        dense_ids = package["chunk_ids"].tolist()
        vectors = np.asarray(package["vectors"], dtype=np.float32)
        signature = str(package["signature"].item())
    if signature != manifest.get("signature"):
        raise RuntimeError("Dense index signature != manifest signature")
    if manifest.get("index_file") != "dense_index.npz":
        raise RuntimeError("Unexpected index file in manifest")
    expected_ids = [r["chunk_id"] for r in rows
                    if isinstance(r.get("semantic_text"), str) and r["semantic_text"].strip()]
    if dense_ids != expected_ids or len(dense_ids) != manifest.get("embedded_chunks"):
        raise RuntimeError("Dense IDs do not match current corpus searchable row order")
    if vectors.shape != (len(dense_ids), 1024) or not np.isfinite(vectors).all():
        raise RuntimeError(f"Invalid Dense vectors shape/values: {vectors.shape}")
    if not np.allclose(np.linalg.norm(vectors, axis=1), 1.0, atol=1e-4):
        raise RuntimeError("Dense vectors not L2-normalized")
    tags = api_json(args.api.rstrip("/") + "/api/tags").get("models") or []
    matches = [t for t in tags
               if (t.get("name") == manifest.get("model") or t.get("model") == manifest.get("model"))]
    if len(matches) != 1 or matches[0].get("digest") != manifest.get("model_digest"):
        raise RuntimeError("Live Ollama model digest differs from indexed model; refusing mixed-model evaluation")
    return bench, manifest, questions, relevant_map, valid_ids, dense_ids, vectors


def summarise(rows, group, method):
    selected = [r["methods"][method]["metrics"] for r in rows
                if group == "all" or r["group"] == group]
    if not selected:
        return None
    size = len(selected)
    return {"n": size, "hit_at_1": sum(m["hit_at_1"] for m in selected) / size,
            "hit_at_5": sum(m["hit_at_5"] for m in selected) / size,
            "mrr_at_5": sum(m["mrr_at_5"] for m in selected) / size}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--bm25", type=Path, default=DEFAULT_BM25)
    parser.add_argument("--book-root", type=Path, required=True)
    parser.add_argument("--chunks", type=Path, required=True)
    parser.add_argument("--dense-dir", type=Path, required=True)
    parser.add_argument("--api", default="http://127.0.0.1:12435")
    parser.add_argument("--retrieval-depth", type=int, default=50)
    parser.add_argument("--rrf-k", type=int, default=60)
    parser.add_argument("--report-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.retrieval_depth < 5 or args.rrf_k < 1:
        parser.error("retrieval-depth must be >=5 and rrf-k must be positive")
    bench, manifest, questions, relevant_map, valid_ids, dense_ids, vectors = load_data(args)
    print(f"Benchmark: {bench['benchmark_id']} ({len(questions)} questions)")
    print(f"Corpus: {len(valid_ids)} chunks; Dense: {vectors.shape[0]} x {vectors.shape[1]}")
    print(f"Model: {manifest['model']} (matching SHA and Ollama digest)")
    print(f"BM25 CLI: {args.bm25}")
    print(f"RRF: depth={args.retrieval_depth}, k={args.rrf_k}", flush=True)
    records = []
    for q in questions:
        relevant = relevant_map[q["id"]]
        bm_ids, bm_latency = search_bm25(
            Path(sys.executable), args.bm25, args.book_root, q["query"],
            args.retrieval_depth, valid_ids
        )
        dense_all, dense_latency = dense_rank(args.api, manifest["model"],
                                             q["query"], vectors, dense_ids)
        fused = rrf_rank(bm_ids, dense_all[:args.retrieval_depth], args.rrf_k)
        ordered = {"BM25": bm_ids, "Dense": dense_all, "RRF": fused}
        result = {"id": q["id"], "group": q["group"], "query": q["query"],
                  "relevant_chunk_ids": sorted(relevant), "methods": {}}
        for name, order in ordered.items():
            result["methods"][name] = {
                "top5": order[:5],
                "first_relevant_rank_in_retrieved": full_first_relevant_rank(order, relevant),
                "metrics": metrics(order, relevant),
            }
        result["latency_seconds"] = {"bm25_cli": round(bm_latency, 3),
                                     "dense_api": round(dense_latency, 3)}
        records.append(result)
        summary_line = "  ".join(
            f"{name}={result['methods'][name]['metrics']['first_relevant_rank_at_5'] or '-'}"
            for name in ordered
        )
        print(f"{q['id']:<3} {summary_line}  (first relevant rank within top 5)", flush=True)
    summaries = {
        group: {method: summarise(records, group, method)
                for method in ("BM25", "Dense", "RRF")}
        for group in ("all", "keyword", "semantic")
    }
    print("\nMETRICS (Hit@1 / Hit@5 / MRR@5):")
    for group in summaries:
        for method, vals in summaries[group].items():
            if vals:
                print(f"  {group:8} {method:6} n={vals['n']}: "
                      f"{vals['hit_at_1']:.3f} / {vals['hit_at_5']:.3f} / {vals['mrr_at_5']:.3f}")
    payload = {
        "report_schema": "localmm_hybrid_retrieval_eval_v1",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "benchmark_id": bench["benchmark_id"],
        "benchmark_sha256": digest_file(args.benchmark),
        "source_sha256": manifest["source_sha256"],
        "model": manifest["model"],
        "model_digest": manifest["model_digest"],
        "rrf_k": args.rrf_k,
        "retrieval_depth": args.retrieval_depth,
        "summary": summaries,
        "questions": records,
        "caveat": "User-provided benchmark: exploratory; multiple relevant chunk IDs count as any-hit."
    }
    args.report_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.report_dir / f"retrieval_eval_v1_{timestamp}.json"
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(f"\nREPORT: {output}")
    print("RESULT: PASS - BM25 vs Dense vs RRF benchmark finished")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"RESULT: FAIL - {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
