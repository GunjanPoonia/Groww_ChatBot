"""Embed a question and return the top matching chunks."""

from __future__ import annotations

import json
import os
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
    score = sum(1 for t in q_tokens if t in h_tokens)
    # small boost for contiguous phrase/name matches
    ql = question.lower()
    for phrase in ["expense ratio", "exit load", "minimum sip", "minimum lump", "riskometer", "benchmark", "lock-in", "capital gain", "statement", "download"]:
        if phrase in ql and phrase in hay:
            score += 2
    return score


def _load_chunks_for_search(chunks_path) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    try:
        with open(chunks_path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict):
                    chunks.append(obj)
    except OSError:
        return []
    return chunks


def _local_retrieve(question: str, settings) -> dict[str, Any]:
    """Lightweight lexical retrieval over bundled chunks.jsonl (Vercel-friendly)."""
    chunks = _load_chunks_for_search(settings.chunks_path)
    if not chunks:
        raise RetrievalError("No index. Run python -m src.ingest all.")

    scored: list[dict[str, Any]] = []
    for chunk in chunks:
        hit = {
            "chunk_id": str(chunk.get("chunk_id") or ""),
            "text": str(chunk.get("text") or ""),
            "source_url": str(chunk.get("source_url") or ""),
            "title": str(chunk.get("title") or ""),
            "amc": str(chunk.get("amc") or ""),
            "kind": str(chunk.get("kind") or ""),
            "distance": None,
        }
        score = _lexical_score(question, hit)
        if score > 0:
            hit["_lex"] = score
            scored.append(hit)

    scored.sort(key=lambda h: (-h.get("_lex", 0), 0 if h.get("kind") == "fact" else 1, h.get("chunk_id", "")))
    n_results = max(1, int(settings.top_k))
    hits: list[dict[str, Any]] = []
    for hit in scored[:n_results]:
        hit.pop("_lex", None)
        hit["score"] = None
        hits.append(hit)

    # If nothing matched lexically, return top-k fact chunks as a safe fallback.
    if not hits:
        for chunk in chunks:
            if chunk.get("kind") != "fact":
                continue
            hits.append({
                "chunk_id": str(chunk.get("chunk_id") or ""),
                "text": str(chunk.get("text") or ""),
                "source_url": str(chunk.get("source_url") or ""),
                "title": str(chunk.get("title") or ""),
                "amc": str(chunk.get("amc") or ""),
                "kind": str(chunk.get("kind") or ""),
                "distance": None,
                "score": None,
            })
            if len(hits) >= n_results:
                break

    return {
        "question": question,
        "blocked": False,
        "trace_id": None,
        "trace_path": None,
        "model_id": "lexical-local",
        "hits": hits,
    }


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

    # Vercel/serverless-friendly path: use bundled chunks.jsonl lexical retrieval.
    # (Avoids torch/sentence-transformers and keeps cold start small.)
    if os.environ.get("VERCEL") or os.environ.get("USE_LOCAL_RETRIEVAL") == "1":
        return _local_retrieve(question, settings)

    import chromadb
    from src.ingest.embed import embed_texts

    if not settings.chroma_path.exists():
        # Fallback to local lexical retrieval if chunks are present.
        if settings.chunks_path.exists():
            return _local_retrieve(question, settings)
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
            if settings.chunks_path.exists():
                return _local_retrieve(question, settings)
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
    fetch_n = max(n_results, min(20, n_results * 4))
    if count is not None and count > 0:
        fetch_n = min(fetch_n, count)

    result = _safe_query_collection(collection, query_embedding=query_embedding, n_results=fetch_n)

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

    trace_path = None
    trace_id = None
    try:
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
    except OSError:
        # Read-only FS (e.g. Vercel) - tracing is best-effort.
        trace_path = None

    return {
        "question": question,
        "blocked": False,
        "trace_id": trace_id,
        "trace_path": trace_path,
        "model_id": settings.embedding_model,
        "hits": hits,
    }
