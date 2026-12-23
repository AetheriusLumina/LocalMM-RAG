"""Versioned lexical/dense indexes with explicit embedding runtime options."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import unicodedata
import time
from urllib.request import Request, urlopen
from .cancellation import checkpoint,RequestCancelled,current_cancellation
from .http_cancel import loopback_json

TOKENIZER_VERSION = "jieba-han-bigram-v1"


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for part in iter(lambda: stream.read(1048576), b""):
            digest.update(part)
    return digest.hexdigest()


def remaining_timeout(deadline=None,maximum=180):
    """Share one monotonic request budget across successive blocking stages."""
    checkpoint()
    seconds=maximum if deadline is None else min(maximum,deadline-time.monotonic())
    if seconds<=0:raise TimeoutError('RAG request time budget exhausted')
    return seconds


def api_json(url, payload=None,deadline=None):
    if current_cancellation() is not None:
        result=loopback_json(url,payload,remaining_timeout(deadline))
    else:
        result=_legacy_api_json(url,payload,deadline)
    try:
        remaining_timeout(deadline)
    except RequestCancelled as error:
        error.completed_http_responses=getattr(error,'completed_http_responses',[])+[
            {'url':url,'payload':payload,'response':result}]
        raise
    return result


def _legacy_api_json(url,payload,deadline):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=data, headers={"Content-Type":"application/json"})
    with urlopen(request, timeout=remaining_timeout(deadline)) as response:
        result=json.load(response)
    try:
        remaining_timeout(deadline)
    except RequestCancelled as error:
        # The provider already completed: preserve the exact response for the
        # outer private trace before cancellation bypasses the normal auditor.
        error.completed_http_responses=getattr(error,'completed_http_responses',[])+[
            {'url':url,'payload':payload,'response':result}]
        raise
    return result


def tokenize(text):
    """Preserve the established NFKC/jieba/Han-bigram baseline tokenizer."""
    import jieba
    text = unicodedata.normalize("NFKC", str(text or "")).lower()
    tokens = []
    for word in jieba.cut(text, cut_all=False):
        for term in re.findall(r"[\u4e00-\u9fff]+|[a-z0-9]+", word):
            if len(term) >= 2 or term.isdigit():
                tokens.append(term)
    for segment in re.findall(r"[\u4e00-\u9fff]+", text):
        tokens.extend(segment[i:i+2] for i in range(len(segment)-1))
    return tokens


def searchable_text(chunk):
    parts = [str(chunk.get("semantic_text") or chunk.get("text") or "")]
    for key in ("heading_path", "captions", "figure_ids", "table_ids"):
        parts.extend(str(item) for item in chunk.get(key) or [])
    return "\n".join(parts)


def load_corpus(path):
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    ids = [row["chunk_id"] for row in rows]
    if not rows or len(set(ids)) != len(ids):
        raise ValueError("Corpus is empty or contains duplicate IDs")
    return rows


def embedding_payload(texts, model, num_ctx=8192, num_batch=8192):
    """Keep both context and physical-token batch limits visible and reproducible."""
    if not texts or any(not isinstance(text,str) or not text.strip() for text in texts) or num_ctx < 1 or num_batch < 1:
        raise ValueError("Embedding requires nonempty texts and positive limits")
    return {"model":model, "input":list(texts), "truncate":False, "keep_alive":"2m",
            "options":{"num_ctx":num_ctx,"num_batch":num_batch}}


def index_signature(corpus_sha, model_digest, chunk_ids, num_ctx, num_batch):
    """Bind corpus, model, ID order, and runtime options to the index identity."""
    payload = {"source_sha256":corpus_sha,"model_digest":model_digest,"chunk_ids":list(chunk_ids),
               "options":{"num_ctx":num_ctx,"num_batch":num_batch},"truncate":False}
    return hashlib.sha256(json.dumps(payload,sort_keys=True).encode("utf-8")).hexdigest()


def write_json(path, payload):
    with path.open("x",encoding="utf-8",newline="\n") as stream:
        json.dump(payload,stream,ensure_ascii=False,indent=2)
        stream.write("\n")


def save_vectors(path, chunk_ids, vectors, signature):
    import numpy as np
    from tempfile import NamedTemporaryFile
    # Stage beside the index for atomic replacement. A short unique name also
    # fits Windows installations where adding ".tmp" exceeds MAX_PATH.
    with NamedTemporaryFile(dir=path.parent, prefix="v", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            np.savez_compressed(stream, chunk_ids=np.asarray(chunk_ids), vectors=vectors,
                                signature=np.asarray(signature))
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def build_dense(corpus, output, api="http://127.0.0.1:11435", model="bge-m3:567m-fp16", num_ctx=8192, num_batch=8192, batch_size=8):
    """Checkpointed complete embeddings; changed options cannot resume old work."""
    import numpy as np
    rows = load_corpus(corpus)
    selected = [row for row in rows if str(row.get("semantic_text") or "").strip()]
    ids = [row["chunk_id"] for row in selected]
    source_sha = sha256_file(corpus)
    tags = api_json(api.rstrip("/")+"/api/tags")["models"]
    matching = [item for item in tags if item.get("name") == model or item.get("model") == model]
    if len(matching) != 1:
        raise ValueError("Expected exactly one installed embedding model")
    model_digest = matching[0]["digest"]
    signature = index_signature(source_sha,model_digest,ids,num_ctx,num_batch)
    output = Path(output)
    output.mkdir(parents=True,exist_ok=True)
    final, checkpoint = output/"dense_index.npz", output/"checkpoint.npz"
    manifest_path = output/"manifest.json"
    if final.exists() or manifest_path.exists():
        raise FileExistsError("Complete index artifacts already exist; inspect rather than overwrite")
    vectors, start = np.empty((len(ids),1024),dtype=np.float32), 0
    if checkpoint.exists():
        with np.load(checkpoint,allow_pickle=False) as saved:
            saved_ids = saved["chunk_ids"].tolist()
            if str(saved["signature"].item()) != signature or saved_ids != ids[:len(saved_ids)]:
                raise ValueError("Checkpoint inputs, model, or runtime settings differ")
            start = len(saved_ids)
            vectors[:start] = saved["vectors"]
    print(f"Dense inputs={len(rows)}, searchable={len(ids)}, resume={start}, num_ctx={num_ctx}, num_batch={num_batch}, truncate=False",flush=True)
    for pos in range(start,len(ids),batch_size):
        batch = selected[pos:pos+batch_size]
        response = api_json(api.rstrip("/")+"/api/embed",embedding_payload([row["semantic_text"] for row in batch],model,num_ctx,num_batch))
        values = np.asarray(response.get("embeddings"),dtype=np.float32)
        if values.shape != (len(batch),1024) or not np.isfinite(values).all():
            raise ValueError("Invalid embedding dimensions or values")
        norms = np.linalg.norm(values,axis=1)
        if (norms <= 1e-8).any():
            raise ValueError("Zero embedding vector")
        vectors[pos:pos+len(batch)] = values/norms[:,None]
        done = pos+len(batch)
        if done % (batch_size*4) == 0 or done == len(ids):
            save_vectors(checkpoint,ids[:done],vectors[:done],signature)
            print(f"Indexed: {done}/{len(ids)}",flush=True)
    if sha256_file(corpus) != source_sha:
        raise ValueError("Corpus changed during indexing")
    save_vectors(final,ids,vectors,signature)
    write_json(manifest_path,{"schema":"localmm-rag.dense.v2","created_utc":datetime.now(timezone.utc).isoformat(),
                              "source_sha256":source_sha,"model":model,"model_digest":model_digest,"dimensions":1024,
                              "total_chunks":len(rows),"embedded_chunks":len(ids),"signature":signature,
                              "embedding_options":{"num_ctx":num_ctx,"num_batch":num_batch},"truncate":False,
                              "index_file":"dense_index.npz","code_sha256":sha256_file(Path(__file__))})
    print("RESULT: PASS - complete nontruncated versioned Dense index",flush=True)


def build_bm25(corpus, output):
    rows = load_corpus(corpus)
    output = Path(output)
    if output.exists():
        raise FileExistsError("Lexical output already exists; refusing to overwrite")
    records = []
    for row in rows:
        if row.get("text_searchable"):
            tokens = tokenize(searchable_text(row))
            if tokens:
                records.append({"chunk_id":row["chunk_id"],"tokens":tokens})
    if not records:
        raise ValueError("No lexical candidates")
    output.mkdir(parents=True)
    with (output/"bm25_index.jsonl").open("x",encoding="utf-8",newline="\n") as stream:
        for row in records:
            stream.write(json.dumps(row,ensure_ascii=False)+"\n")
    write_json(output/"manifest.json",{"source_sha256":sha256_file(corpus),"tokenizer":TOKENIZER_VERSION,
                                      "indexed_chunks":len(records),"k1":1.5,"b":0.75,
                                      "code_sha256":sha256_file(Path(__file__))})
    print(f"RESULT: PASS - BM25 indexed {len(records)} chunks",flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind",choices=("dense","bm25"),required=True)
    parser.add_argument("--corpus",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    if args.kind == "dense":
        build_dense(args.corpus,args.output)
    else:
        build_bm25(args.corpus,args.output)


if __name__ == "__main__":
    main()
