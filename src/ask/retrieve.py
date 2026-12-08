"""Embed a question and return the top matching chunks."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from src.ask.guard import guard_question
from src.config import load_settings
from src.ingest.embed import embed_texts


class RetrievalError(RuntimeError):
    """Raised when retrieval cannot run (e.g. missing index)."""


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _trace_path(settings) -> str:
    settings.traces_dir.mkdir(parents=True, exist_ok=True)
    trace_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    return str(settings.traces_dir / f"{trace_id}.json"), trace_id


def _safe_query_collection(collection, *, query_embedding: list[float], n_results: int):
    """Query collection across chromadb API variants."""
    try:
        return collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            include=["documents", "metadatas", "distances"],
        )
    except TypeError:
        # Older/newer client variants may differ; fall back to default include.
        return collection.query(query_embeddings=[query_embedding], n_results=n_results)


_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOP = {
    "what", "is", "the", "of", "a", "an", "how", "do", "i", "to", "for", "in",
    "fund", "direct", "plan", "growth", "mutual", "scheme", "download",
}


def _lexical_score(question: str, hit: dict[str, Any]) -> int:
    """Simple token-overlap score to prefer chunks that name the asked entity."""
    q_tokens = {t for t in _TOKEN_RE.findall(question.lower()) if len(t) > 2 and t not in _STOP}
    if not q_tokens:
        return 0
    hay = " ".join(
        [str(hit.get("text") or ""), str(hit.get("source_url") or ""), str(hit.get("title") or "")]
    ).lower()
    h_tokens = set(_TOKEN_RE.findall(hay))
    return sum(1 for t in q_tokens if t in h_tokens)


def retrieve(question: str) -> dict[str, Any]:
    """Retrieve top matching chunks for a question.

    Returns a dict with keys: question, blocked, message?, trace_id?, model_id, hits.
    Raises RetrievalError when the index is missing.
    """
    settings = load_settings()
    question = (question or "").strip()

    blocked_message = guard_question(question)
    if blocked_message:
        # Do not embed, query, or write a trace.
        return {
            "question": question,
            "blocked": True,
            "message": blocked_message,
            "model_id": settings.embedding_model,
            "hits": [],
        }

    import chromadb

    if not settings.chroma_path.exists():
        raise RetrievalError("No index. Run python -m src.ingest all.")

    client = chromadb.PersistentClient(path=str(settings.chroma_path))

    try:
        collection = client.get_collection(settings.collection_name)
    except Exception:
        # Treat missing collection as missing index.
        existing = set()
        try:
            for c in client.list_collections():
                existing.add(c.name if hasattr(c, "name") else str(c))
        except Exception:
            existing = set()
        if settings.collection_name not in existing:
            raise RetrievalError("No index. Run python -m src.ingest all.")
        raise

    # Embed the question with the same model as ingestion.
    query_vector = embed_texts([question], model_name=settings.embedding_model)
    if query_vector.shape[0] != 1:
        raise RetrievalError("Failed to embed question.")
    query_embedding = query_vector[0].astype("float32").tolist()

    n_results = max(1, int(settings.top_k))
    try:
        count = int(collection.count())
    except Exception:
        count = None
    if count is not None and count > 0:
        n_results = min(n_results, count)

    result = _safe_query_collection(collection, query_embedding=query_embedding, n_results=n_results)

    ids = (result.get("ids") or [[]])[0] or []
    documents = (result.get("documents") or [[]])[0] or []
    metadatas = (result.get("metadatas") or [[]])[0] or []
    distances = (result.get("distances") or [[]])[0] or []

    hits: list[dict[str, Any]] = []
    for i in range(len(ids)):
        metadata = metadatas[i] if i < len(metadatas) and isinstance(metadatas[i], dict) else {}
        distance = distances[i] if i < len(distances) else None
        score = None
        if isinstance(distance, (int, float)):
            # Cosine distance space: similarity score = 1 - distance.
            score = 1.0 - float(distance)
        hit = {
            "chunk_id": str(metadata.get("chunk_id") or ids[i] or ""),
            "source_url": str(metadata.get("source_url") or ""),
            "title": str(metadata.get("title") or ""),
            "text": str(documents[i] if i < len(documents) and documents[i] is not None else ""),
            "score": score,
        }
        hits.append(hit)

    # Re-rank by lexical overlap so the chunk naming the asked scheme/fact wins
    # over semantically-similar siblings, then keep top_k.
    for hit in hits:
        hit["_lex"] = _lexical_score(question, hit)
    hits.sort(
        key=lambda h: (
            -(h.get("_lex") or 0),
            h.get("distance") if h.get("distance") is not None else 1e9,
        )
    )
    for hit in hits:
        hit.pop("_lex", None)
    hits = hits[:n_results]

    trace_path, trace_id = _trace_path(settings)
    trace = {
        "id": trace_id,
        "created_at": _now_utc(),
        "question": question,
        "model_id": settings.embedding_model,
        "collection": settings.collection_name,
        "top_k": n_results,
        "hits": hits,
    }
    with open(trace_path, "w", encoding="utf-8") as handle:
        json.dump(trace, handle, ensure_ascii=False, indent=2)

    return {
        "question": question,
        "blocked": False,
        "trace_id": trace_id,
        "trace_path": trace_path,
        "model_id": settings.embedding_model,
        "hits": hits,
    }
