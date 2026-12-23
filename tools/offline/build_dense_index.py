#!/usr/bin/env python3
"""Build a resumable, provenance-checked Dense index for LocalMM-RAG.

Uses existing chunks.jsonl, Ollama BGE-M3 embedding API, and NumPy.
Does not modify the source corpus, BM25 index, or other services.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from urllib import error, request

import numpy as np


DEFAULT_MODEL = "bge-m3:567m-fp16"
SCHEMA = "localmm_dense_v1"
DIMS = 1024


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(part)
    return digest.hexdigest()


def get_json(url, payload=None, retries=1):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last_error = None
    for attempt in range(retries):
        try:
            req = request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json; charset=utf-8"},
                method="GET" if payload is None else "POST",
            )
            with request.urlopen(req, timeout=180) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except error.HTTPError as exc:
            details = exc.read(1200).decode("utf-8", errors="replace")
            # Client errors should not be retried (e.g. truncate=false length failure).
            if exc.code < 500:
                raise RuntimeError(f"HTTP {exc.code} at {url}: {details}") from exc
            last_error = f"HTTP {exc.code}: {details}"
        except (error.URLError, TimeoutError, OSError) as exc:
            last_error = str(exc)
        if attempt + 1 < retries:
            wait = min(2 ** (attempt + 1), 8)
            print(f"Network/API retry {attempt + 1}/{retries - 1}: {last_error}; wait {wait}s", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"API request failed ({url}): {last_error}")


def get_model_digest(api, model):
    result = get_json(f"{api}/api/tags")
    models = result.get("models") or []
    matches = [m for m in models if m.get("name") == model or m.get("model") == model]
    if len(matches) != 1 or not matches[0].get("digest"):
        raise RuntimeError(f"Unable to resolve a unique digest for {model} from Ollama /api/tags")
    return matches[0]["digest"]


def load_chunks(path):
    rows = []
    seen = set()
    total = 0
    with path.open("r", encoding="utf-8-sig") as stream:
        for lineno, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            total += 1
            item = json.loads(line)
            text = item.get("semantic_text")
            if not isinstance(text, str) or not text.strip():
                continue
            chunk_id = item.get("chunk_id")
            if not isinstance(chunk_id, str) or not chunk_id or chunk_id in seen:
                raise ValueError(f"Missing or duplicated chunk_id at JSONL line {lineno}: {chunk_id}")
            seen.add(chunk_id)
            rows.append((chunk_id, text))
    if not rows:
        raise RuntimeError("No searchable semantic_text found")
    return rows, total


def save_npz_atomic(path, ids, vectors, signature):
    temp_path = path.with_name(path.name + ".tmp")
    # Open the file ourselves to prevent np.savez_compressed adding its own suffix.
    try:
        with temp_path.open("wb") as stream:
            np.savez_compressed(
                stream,
                chunk_ids=np.asarray(ids, dtype=np.str_),
                vectors=np.asarray(vectors, dtype=np.float32),
                signature=np.asarray(signature, dtype=np.str_),
            )
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def read_npz(path):
    with np.load(path, allow_pickle=False) as bundle:
        return (
            bundle["chunk_ids"].tolist(),
            bundle["vectors"].astype(np.float32),
            str(bundle["signature"].item()),
        )


def write_manifest_atomic(path, contents):
    temp_path = path.with_name(path.name + ".tmp")
    try:
        with temp_path.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(contents, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunks", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--api", default="http://127.0.0.1:12435")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--checkpoint-every", type=int, default=4, help="Save every N batches")
    args = parser.parse_args()

    if args.batch_size < 1 or args.checkpoint_every < 1:
        parser.error("batch-size and checkpoint-every must be positive")
    if not args.chunks.is_file():
        raise FileNotFoundError(f"Corpus not found: {args.chunks}")
    output = args.output or (args.chunks.parent / "dense" / "bge_m3_567m_fp16_v1")
    api = args.api.rstrip("/")
    rows, source_count = load_chunks(args.chunks)
    chunk_ids = [item[0] for item in rows]
    source_sha = sha256_file(args.chunks)
    digest = get_model_digest(api, args.model)
    signature_data = {
        "schema": SCHEMA,
        "source_sha256": source_sha,
        "model": args.model,
        "model_digest": digest,
        "dimensions": DIMS,
        "ids_sha256": hashlib.sha256("\n".join(chunk_ids).encode("utf-8")).hexdigest(),
    }
    signature = hashlib.sha256(json.dumps(signature_data, sort_keys=True).encode("utf-8")).hexdigest()
    output.mkdir(parents=True, exist_ok=True)
    partial = output / "dense_index.partial.npz"
    final = output / "dense_index.npz"
    manifest = output / "manifest.json"

    print(f"Source: {args.chunks}")
    print(f"Corpus rows: {source_count}; searchable texts: {len(rows)}; skipped: {source_count - len(rows)}")
    print(f"Longest text (characters): {max(len(text) for _, text in rows)}")
    print(f"Model: {args.model}; digest: {digest}")
    print("Ollama truncate=false: long inputs will raise an error, never silently truncate")
    print(f"Output: {output}", flush=True)

    if final.exists() or manifest.exists():
        if not final.exists() or not manifest.exists():
            raise RuntimeError("Final index or manifest missing: inspect outputs; nothing overwritten")
        existing = json.loads(manifest.read_text(encoding="utf-8-sig"))
        if existing.get("signature") != signature:
            raise RuntimeError("Existing index uses different model or corpus; refusing to overwrite")
        stored_ids, stored_vectors, stored_signature = read_npz(final)
        if stored_signature != signature or stored_ids != chunk_ids or stored_vectors.shape != (len(rows), DIMS):
            raise RuntimeError("Existing index failed validation")
        if not np.isfinite(stored_vectors).all():
            raise RuntimeError("Existing index has nonfinite values")
        print("RESULT: PASS - Existing Dense index verified; no new embedding calls")
        return 0

    vectors = np.empty((len(rows), DIMS), dtype=np.float32)
    start = 0
    if partial.exists():
        partial_ids, partial_vectors, partial_signature = read_npz(partial)
        start = len(partial_ids)
        if (partial_signature != signature or partial_ids != chunk_ids[:start]
                or partial_vectors.shape != (start, DIMS)
                or not np.isfinite(partial_vectors).all()):
            raise RuntimeError("Checkpoint does not match current corpus/model; refusing to resume")
        vectors[:start] = partial_vectors
        print(f"Resume from verified checkpoint: {start}/{len(rows)}", flush=True)

    batch_count = 0
    for pos in range(start, len(rows), args.batch_size):
        current = rows[pos:pos + args.batch_size]
        payload = {
            "model": args.model,
            "input": [item[1] for item in current],
            "truncate": False,
            "keep_alive": "2m",
        }
        result = get_json(f"{api}/api/embed", payload, retries=3)
        samples = result.get("embeddings")
        if not isinstance(samples, list) or len(samples) != len(current):
            raise RuntimeError(f"Unexpected embedding count at index {pos}")
        arr = np.asarray(samples, dtype=np.float32)
        if arr.shape != (len(current), DIMS) or not np.isfinite(arr).all():
            raise RuntimeError(f"Unexpected/nonfinite vectors at index {pos}: {arr.shape}")
        lengths = np.linalg.norm(arr, axis=1)
        if not np.isfinite(lengths).all() or (lengths <= 1e-8).any():
            raise RuntimeError(f"Invalid vector norms at index {pos}")
        vectors[pos:pos + len(current)] = arr / lengths[:, None]
        batch_count += 1
        completed = pos + len(current)
        if batch_count % args.checkpoint_every == 0 or completed == len(rows):
            save_npz_atomic(partial, chunk_ids[:completed], vectors[:completed], signature)
            print(f"Indexed: {completed}/{len(rows)} (checkpoint saved)", flush=True)

    save_npz_atomic(final, chunk_ids, vectors, signature)
    write_manifest_atomic(manifest, {
        **signature_data,
        "signature": signature,
        "source_chunks": str(args.chunks),
        "total_chunks": source_count,
        "embedded_chunks": len(rows),
        "skipped_chunks": source_count - len(rows),
        "vector_format": "float32, L2-normalized, cosine similarity by dot product",
        "index_file": final.name,
    })
    if partial.exists():
        partial.unlink()
    print(f"RESULT: PASS - Dense index built: {len(rows)} x {DIMS}", flush=True)
    print(f"FILES: {final} ; {manifest}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"RESULT: FAIL - {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
