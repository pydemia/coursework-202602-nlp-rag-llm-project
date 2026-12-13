"""Local Korean/English retrieval embeddings for the jobs LightRAG workspace."""

import asyncio
from functools import lru_cache
import os
from pathlib import Path
import tempfile
from urllib.request import urlretrieve

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from lightrag.utils import EmbeddingFunc


MODEL = "multilingual-e5-small"
REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
BASE_URL = f"https://huggingface.co/Xenova/{MODEL}/resolve/{REVISION}"


@lru_cache(maxsize=1)
def _model():
    root = Path(os.getenv("JOBS_EMBEDDING_DIR", Path.home() / ".cache" / "jobs-lightrag" / REVISION))
    root.mkdir(parents=True, exist_ok=True)
    for name, remote in (("model_fp16.onnx", "onnx/model_fp16.onnx"), ("tokenizer.json", "tokenizer.json")):
        if not (root / name).is_file():
            with tempfile.NamedTemporaryFile(dir=root, delete=False) as temporary:
                path = Path(temporary.name)
            try:
                urlretrieve(f"{BASE_URL}/{remote}", path)
                path.replace(root / name)
            finally:
                path.unlink(missing_ok=True)
    tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=512)
    tokenizer.no_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(6, os.cpu_count() or 1)
    options.inter_op_num_threads = 1
    providers = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider")
                 if p in ort.get_available_providers()]
    session = ort.InferenceSession(str(root / "model_fp16.onnx"), options, providers=providers)
    return tokenizer, session


def _search_text(text: str) -> str:
    # Prefer the source's concise Korean description for a whole-job vector.
    # Retrieval always returns the full original document, including its URLs.
    if not text.startswith("공고 ID:"):
        return text
    header, _, body = text.partition("\n\n")
    header = "\n".join(line for line in header.splitlines() if line.startswith(
        ("공고 제목:", "모집 회사:", "직무:", "세부 직무:", "경력 구분:", "고용 형태:")
    ))
    detail, _, summary = body.partition("출처 제공 AI 요약\n")
    return "\n".join((header, summary.strip(), detail.strip()))


def _encode(texts, context):
    tokenizer, session = _model()
    prefix = "query: " if context == "query" else "passage: "
    rows = tokenizer.encode_batch([prefix + _search_text(text) for text in texts])
    vectors = np.empty((len(rows), 384), dtype=np.float32)
    ordered = sorted(range(len(rows)), key=lambda i: len(rows[i].ids))
    for start in range(0, len(ordered), 16):
        batch = ordered[start:start + 16]
        width = max(len(rows[i].ids) for i in batch)
        ids = np.full((len(batch), width), 1, dtype=np.int64)  # XLM-R padding ID
        mask = np.zeros_like(ids)
        for j, i in enumerate(batch):
            token_ids = rows[i].ids
            ids[j, :len(token_ids)] = token_ids
            mask[j, :len(token_ids)] = 1
        hidden, = session.run(None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)})
        pooled = np.einsum("btd,bt->bd", hidden, mask.astype(np.float32))
        vectors[batch] = pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
    return vectors


def make_embedding():
    async def embed(texts, context="document"):
        return await asyncio.to_thread(_encode, texts, context)

    return EmbeddingFunc(embedding_dim=384, max_token_size=512, func=embed,
                         model_name=MODEL, supports_asymmetric=True)
