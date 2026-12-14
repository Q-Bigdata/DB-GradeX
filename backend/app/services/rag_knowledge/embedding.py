"""DashScope embedding API wrapper for RAG knowledge base.

Uses the text-embedding-v3 model from Alibaba Cloud DashScope,
which is compatible with the existing Qwen API key in .env.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from backend.app.core.config import get_settings

logger = logging.getLogger("rag_knowledge.embedding")

_DASHSCOPE_EMBEDDING_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/embeddings"
_DEFAULT_MODEL = "text-embedding-v3"
_MAX_BATCH_SIZE = 10                               
_EMBEDDING_DIMENSION = 1024


def _get_api_key() -> str:
    s = get_settings()
    return s.llm_api_key or s.qwen_api_key or ""


def embed_texts(
    texts: list[str],
    model: str = _DEFAULT_MODEL,
    dimension: int = _EMBEDDING_DIMENSION,
) -> list[list[float]]:
    """Embed a list of texts using the DashScope embedding API.

    Automatically handles batching for large input lists.
    Returns a list of embedding vectors, one per input text.
    """
    api_key = _get_api_key()
    if not api_key:
        raise RuntimeError(
            "No API key configured for embedding. "
            "Set LLM_API_KEY or QWEN_API_KEY in .env"
        )

    all_embeddings: list[list[float]] = []

    for batch_start in range(0, len(texts), _MAX_BATCH_SIZE):
        batch = texts[batch_start : batch_start + _MAX_BATCH_SIZE]
        payload: dict[str, Any] = {
            "model": model,
            "input": batch,
            "encoding_format": "float",
        }
        if dimension:
            payload["dimensions"] = dimension

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        for attempt in range(3):
            try:
                with httpx.Client(timeout=60) as client:
                    resp = client.post(
                        _DASHSCOPE_EMBEDDING_URL,
                        json=payload,
                        headers=headers,
                    )

                if resp.status_code == 429:
                    wait = min(2 ** attempt * 2, 30)
                    logger.warning(
                        f"[embedding] Rate limited, waiting {wait}s (attempt {attempt + 1}/3)"
                    )
                    time.sleep(wait)
                    continue

                if resp.status_code >= 400:
                    raise RuntimeError(
                        f"Embedding API error {resp.status_code}: {resp.text[:300]}"
                    )

                data = resp.json()
                batch_embeddings = [
                    item["embedding"]
                    for item in sorted(data["data"], key=lambda x: x["index"])
                ]
                all_embeddings.extend(batch_embeddings)
                break

            except httpx.HTTPError as exc:
                if attempt < 2:
                    logger.warning(f"[embedding] HTTP error, retrying: {exc}")
                    time.sleep(2)
                else:
                    raise

                                                            
        if batch_start + _MAX_BATCH_SIZE < len(texts):
            time.sleep(0.5)

    return all_embeddings


def embed_query(
    query: str,
    model: str = _DEFAULT_MODEL,
    dimension: int = _EMBEDDING_DIMENSION,
) -> list[float]:
    """Embed a single query string. Convenience wrapper around embed_texts."""
    results = embed_texts([query], model=model, dimension=dimension)
    return results[0]
