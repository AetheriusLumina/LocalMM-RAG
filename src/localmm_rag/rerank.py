"""Local Transformers adapters for pinned Qwen3 and BGE rerankers."""

import math
from pathlib import Path
from .indexing import remaining_timeout
from .cancellation import retain_completed

# Qwen's official scoring protocol, kept separate from the retrieved document.
# Source: QwenLM/Qwen3-Embedding README (Apache-2.0), pinned in experiment config.
DEFAULT_INSTRUCTION = "Given a web search query, retrieve relevant passages that answer the query"
QWEN_PREFIX = ('<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and the Instruct provided. '
               'Note that the answer can only be "yes" or "no".<|im_end|>\n<|im_start|>user\n')
QWEN_SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"


def assemble_qwen_input(body_ids, prefix_ids, suffix_ids, max_length):
    """Reserve the official scoring suffix and report any document truncation."""
    budget = max_length - len(prefix_ids) - len(suffix_ids)
    if budget < 1:
        raise ValueError("Token budget leaves no room for the query/document")
    used = list(prefix_ids) + list(body_ids[:budget]) + list(suffix_ids)
    return {"input_ids": used,
            "original_tokens": len(prefix_ids) + len(body_ids) + len(suffix_ids),
            "used_tokens": len(used), "truncated": len(body_ids) > budget}


def rank_scores(chunk_ids, scores):
    """Reject invalid model evidence and return deterministic descending ranks."""
    if len(chunk_ids) != len(scores) or len(set(chunk_ids)) != len(chunk_ids):
        raise ValueError("Candidate IDs must be unique and match the score count")
    if not all(math.isfinite(float(score)) for score in scores):
        raise ValueError("Model returned a nonfinite relevance score")
    return [chunk_ids[i] for i in sorted(range(len(scores)), key=lambda i: (-float(scores[i]), chunk_ids[i]))]


class LocalReranker:
    """Read-only model inference; no package installs or automatic remote code.

    We load lazily so callers can audit all token lengths before using the GPU.
    Scores are model relevance values, not calibrated answer probabilities.
    """

    def __init__(self, model_path, kind="qwen3", max_length=2048, batch_size=4, device="cuda"):
        if kind not in ("qwen3", "bge") or max_length < 32 or batch_size < 1:
            raise ValueError("Unsupported model kind or invalid length/batch setting")
        from transformers import AutoTokenizer
        self.kind, self.max_length, self.batch_size, self.device = kind, max_length, batch_size, device
        self.model_path = Path(model_path)
        self.tokenizer = AutoTokenizer.from_pretrained(str(self.model_path), local_files_only=True,
                                                       trust_remote_code=False,
                                                       padding_side="left" if kind == "qwen3" else "right")
        self.model = None
        if kind == "qwen3":
            self.prefix = self.tokenizer.encode(QWEN_PREFIX, add_special_tokens=False)
            self.suffix = self.tokenizer.encode(QWEN_SUFFIX, add_special_tokens=False)
            self.no_id = self.tokenizer.convert_tokens_to_ids("no")
            self.yes_id = self.tokenizer.convert_tokens_to_ids("yes")
            if self.no_id == self.yes_id or self.no_id is None or self.yes_id is None:
                raise ValueError("Tokenizer does not support the official yes/no scoring tokens")

    def prepare(self, query, documents):
        """Tokenize without silently hiding evidence loss from truncation."""
        prepared = []
        for document in documents:
            if self.kind == "qwen3":
                body = f"<Instruct>: {DEFAULT_INSTRUCTION}\n<Query>: {query}\n<Document>: {document}"
                ids = self.tokenizer.encode(body, add_special_tokens=False)
                item = assemble_qwen_input(ids, self.prefix, self.suffix, self.max_length)
            else:
                ids = self.tokenizer.encode(query, document, add_special_tokens=True, truncation=False)
                used = ids
                if len(ids) > self.max_length:
                    # Keep the query intact; any document truncation is recorded.
                    used = self.tokenizer.encode(query, document, add_special_tokens=True,
                                                 truncation="only_second", max_length=self.max_length)
                item = {"input_ids":used, "original_tokens":len(ids),
                        "used_tokens":len(used), "truncated":len(ids) > len(used)}
            prepared.append(item)
        return prepared

    def load(self):
        """Use the already validated CUDA environment, without a silent CPU fallback."""
        if self.model is not None:
            return
        import torch
        from transformers import AutoModelForCausalLM, AutoModelForSequenceClassification
        if self.device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable; refusing to claim a GPU experiment")
        model_class = AutoModelForCausalLM if self.kind == "qwen3" else AutoModelForSequenceClassification
        self.model = model_class.from_pretrained(str(self.model_path), local_files_only=True,
                                                 trust_remote_code=False, dtype=torch.bfloat16,
                                                 attn_implementation="sdpa").to(self.device).eval()

    def score(self, query, documents,deadline=None):
        """Score every pair once, returning token audit fields alongside scores."""
        if not documents:
            return []
        remaining_timeout(deadline)
        import torch
        prepared = self.prepare(query, documents)
        remaining_timeout(deadline)
        self.load()
        results = []
        for start in range(0, len(prepared), self.batch_size):
            remaining_timeout(deadline)
            batch = prepared[start:start + self.batch_size]
            inputs = self.tokenizer.pad({"input_ids":[item["input_ids"] for item in batch]},
                                        padding=True, return_tensors="pt")
            inputs = {key:value.to(self.device) for key, value in inputs.items()}
            with torch.inference_mode():
                if self.kind == "qwen3":
                    # Only the final position is needed: avoid allocating L*vocab logits.
                    logits = self.model(**inputs, logits_to_keep=1, use_cache=False).logits[:, -1, :]
                    binary = torch.stack((logits[:, self.no_id], logits[:, self.yes_id]), dim=1).float()
                    scores = torch.softmax(binary, dim=1)[:, 1].cpu().tolist()
                else:
                    logits = self.model(**inputs).logits.reshape(-1).float()
                    # Sigmoid preserves the logit ordering; it is not calibration.
                    scores = torch.sigmoid(logits).cpu().tolist()
            for item, score in zip(batch, scores):
                if not math.isfinite(score):
                    raise ValueError("Model returned nonfinite relevance")
                results.append({"score":score, **{key:value for key,value in item.items() if key != "input_ids"}})
            # A later checkpoint may cancel before rank() can map returned
            # values to IDs. Input identity is retained by the caller first.
            retain_completed({'stage':'rerank_batch','query':query,
                'start_document_index':start,'values':results[start:len(results)],
                'model_path':str(self.model_path),'kind':self.kind})
        remaining_timeout(deadline)
        return results
