"""Version-bound retrieval; union preserves evidence without RRF score mixing."""
import json
from pathlib import Path
import numpy as np
from .indexing import (api_json, embedding_payload, index_signature, load_corpus,
                       sha256_file, tokenize, TOKENIZER_VERSION)


def checked_document_vectors(ids, matrix):
    """A loadable NPZ/signature alone does not establish usable embeddings."""
    with np.errstate(over='ignore', invalid='ignore'):
        matrix = np.asarray(matrix, dtype=np.float32)
        if (matrix.ndim != 2 or matrix.shape[0] != len(ids) or not len(ids)
                or matrix.shape[1] < 1 or len(set(ids)) != len(ids)):
            raise ValueError('Embedding dimensions or IDs differ')
        norms = np.linalg.norm(matrix, axis=1)
    if not np.isfinite(matrix).all() or not np.isfinite(norms).all() or (norms <= 1e-8).any():
        raise ValueError('Invalid or zero document embedding')
    return matrix, norms


def vector_ranking(ids, matrix, query, limit):
    matrix, norms = checked_document_vectors(ids, matrix)
    query = np.asarray(query, dtype=np.float32)
    if query.shape != (matrix.shape[1],):
        raise ValueError("Embedding dimensions or IDs differ")
    with np.errstate(over='ignore', invalid='ignore'): query_norm = np.linalg.norm(query)
    if not np.isfinite(query).all() or not np.isfinite(query_norm) or query_norm <= 1e-8:
        raise ValueError("Invalid embedding values")
    scores = (matrix @ (query/query_norm)) / norms
    order = sorted(range(len(ids)), key=lambda i: (-float(scores[i]), ids[i]))[:limit]
    return [{"chunk_id":ids[i], "score":float(scores[i])} for i in order]


def candidate_union(routes):
    """Retain every route's rank and score; these scales are never added."""
    result = {}
    for name, rows in routes.items():
        for rank, row in enumerate(rows, 1):
            result.setdefault(row["chunk_id"], {"chunk_id":row["chunk_id"], "routes":{}})["routes"][name] = {
                "rank":rank, "score":row["score"]}
    return result


class RetrievalIndex:
    def __init__(self, corpus_dir, embedding_api="http://127.0.0.1:11435"):
        from rank_bm25 import BM25Okapi
        self.root, self.api = Path(corpus_dir), embedding_api.rstrip("/")
        corpus = self.root/"chunks.jsonl"
        self.chunks = {row["chunk_id"]:row for row in load_corpus(corpus)}
        self.source_sha = sha256_file(corpus)
        dense_dir = self.root/"indices/dense_bge_m3_ctx8192_batch8192"
        self.manifest = json.loads((dense_dir/"manifest.json").read_text(encoding="utf-8"))
        bm_dir = self.root/"indices/bm25"
        bm = json.loads((bm_dir/"manifest.json").read_text(encoding="utf-8"))
        if any(m["source_sha256"] != self.source_sha for m in (bm, self.manifest)) or bm["tokenizer"] != TOKENIZER_VERSION:
            raise ValueError("Index/corpus/tokenizer identity mismatch")
        with np.load(dense_dir/"dense_index.npz", allow_pickle=False) as saved:
            self.ids, self.vectors = saved["chunk_ids"].tolist(), saved["vectors"].copy()
            options = self.manifest["embedding_options"]
            expected = index_signature(self.source_sha,self.manifest["model_digest"],self.ids,**options)
            if saved["signature"].item() != expected or expected != self.manifest["signature"]:
                raise ValueError("Dense index signature mismatch")
        if self.vectors.shape != (len(self.ids), self.manifest["dimensions"]) or not set(self.ids) <= set(self.chunks):
            raise ValueError("Dense index refers to invalid chunks")
        # Both candidate registration and selected-book loading cross this gate.
        self.vectors, _ = checked_document_vectors(self.ids, self.vectors)
        records = [json.loads(line) for line in (bm_dir/"bm25_index.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        self.bm_ids = [row["chunk_id"] for row in records]
        if len(set(self.bm_ids)) != len(self.bm_ids) or not set(self.bm_ids) <= set(self.chunks):
            raise ValueError("Lexical index refers to invalid chunks")
        self.bm = BM25Okapi([row["tokens"] for row in records], k1=bm["k1"], b=bm["b"])
        self.query_cache = {}

    def embed(self, query,deadline=None):
        if query not in self.query_cache:
            installed = api_json(self.api+"/api/tags",deadline=deadline)["models"]
            match = [m for m in installed if m["name"] == self.manifest["model"]]
            if len(match) != 1 or match[0]["digest"] != self.manifest["model_digest"]:
                raise ValueError("Embedding model differs from index")
            payload = embedding_payload([query], self.manifest["model"], **self.manifest["embedding_options"])
            result = api_json(self.api+"/api/embed", payload,deadline=deadline)
            self.query_cache[query] = result["embeddings"][0]
        return self.query_cache[query]

    def search(self, query, limit=50,deadline=None):
        if not isinstance(query,str) or not query.strip() or len(query)>4000 or not 1 <= limit <= 100:
            raise ValueError("Query or candidate limit invalid")
        dense = vector_ranking(self.ids,self.vectors,self.embed(query,deadline=deadline),limit)
        scores = self.bm.get_scores(tokenize(query))
        order = sorted(range(len(self.bm_ids)),key=lambda i:(-float(scores[i]),self.bm_ids[i]))
        lexical = [{"chunk_id":self.bm_ids[i],"score":float(scores[i])} for i in order if scores[i] > 0][:limit]
        return {"dense":dense,"bm25":lexical}

