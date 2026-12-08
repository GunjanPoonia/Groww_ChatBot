"""Embed chunks and expose embed_texts() for retrieval."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.config import load_settings

_MODEL_CACHE: dict[str, Any] = {}


def _get_model(model_name: str):
    model = _MODEL_CACHE.get(model_name)
    if model is None:
        from sentence_transformers import SentenceTransformer

        model = SentenceTransformer(model_name)
        _MODEL_CACHE[model_name] = model
    return model


def embed_texts(texts: list[str], model_name: str | None = None) -> np.ndarray:
    """Embed texts with the configured sentence-transformer.

    Returns a float32 numpy array of shape (n_texts, dimension) with normalized rows.
    """
    if model_name is None:
        model_name = load_settings().embedding_model
    model = _get_model(model_name)
    if not texts:
        dimension = int(model.get_sentence_embedding_dimension())
        return np.empty((0, dimension), dtype=np.float32)
    vectors = model.encode(
        texts,
        batch_size=32,
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=True,
    )
    return np.asarray(vectors, dtype=np.float32)


def _read_chunks(path: Path) -> list[dict[str, str]]:
    chunks: list[dict[str, str]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                chunks.append({k: str(v) if v is not None else "" for k, v in obj.items()})
    return chunks


def embed_chunks() -> int:
    settings = load_settings()
    chunks_path = settings.chunks_path
    if not chunks_path.is_file():
        print(f"No chunks file: {chunks_path}")
        return 1

    chunks = _read_chunks(chunks_path)
    if not chunks:
        print(f"No chunks in {chunks_path}")
        return 1

    texts = [chunk.get("text", "") for chunk in chunks]
    chunk_ids = [chunk.get("chunk_id", "") for chunk in chunks]

    model_name = settings.embedding_model
    print(f"Embedding {len(texts)} chunks with {model_name}")
    vectors = embed_texts(texts, model_name=model_name)

    if vectors.shape[0] != len(chunks):
        print(f"Embedding count mismatch: got {vectors.shape[0]} vectors for {len(chunks)} chunks")
        return 1

    dimension = int(vectors.shape[1]) if vectors.ndim == 2 and vectors.shape[0] > 0 else 0
    if dimension == 0:
        # should not happen when chunks non-empty, but be safe
        dimension = int(_get_model(model_name).get_sentence_embedding_dimension())

    settings.vectors_path.parent.mkdir(parents=True, exist_ok=True)
    np.save(settings.vectors_path, vectors)

    manifest = {
        "model_id": model_name,
        "dimension": dimension,
        "count": len(chunk_ids),
        "chunk_ids": chunk_ids,
    }
    settings.manifest_path.parent.mkdir(parents=True, exist_ok=True)
    settings.manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"saved {len(chunk_ids)} vectors (dim={dimension}) to {settings.vectors_path}")
    print(f"saved manifest to {settings.manifest_path}")
    return 0


def index_chunks() -> int:
    import numpy as np

    settings = load_settings()
    chunks_path = settings.chunks_path
    vectors_path = settings.vectors_path
    manifest_path = settings.manifest_path

    if not chunks_path.is_file():
        print(f"No chunks file: {chunks_path}")
        return 1
    if not vectors_path.is_file():
        print(f"No vectors file: {vectors_path}")
        return 1
    if not manifest_path.is_file():
        print(f"No manifest file: {manifest_path}")
        return 1

    chunks = _read_chunks(chunks_path)
    if not chunks:
        print(f"No chunks in {chunks_path}")
        return 1

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Invalid manifest: {exc}")
        return 1
    if not isinstance(manifest, dict):
        print("Invalid manifest: expected object")
        return 1

    vectors = np.load(vectors_path)
    if vectors.ndim != 2:
        print(f"Invalid vectors shape: {vectors.shape}")
        return 1
    if vectors.shape[0] != len(chunks):
        print(f"Count mismatch: {vectors.shape[0]} vectors for {len(chunks)} chunks")
        return 1

    manifest_ids = manifest.get("chunk_ids")
    if isinstance(manifest_ids, list):
        if len(manifest_ids) != len(chunks):
            print(f"Count mismatch: manifest has {len(manifest_ids)} ids for {len(chunks)} chunks")
            return 1
        for i, (mid, chunk) in enumerate(zip(manifest_ids, chunks)):
            if str(mid) != chunk.get("chunk_id", ""):
                print(f"Chunk id mismatch at index {i}: manifest={mid!r} chunk={chunk.get('chunk_id')!r}")
                return 1

    import chromadb

    settings.chroma_path.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(settings.chroma_path))

    # Replace the collection so removed URLs disappear on re-run.
    try:
        client.delete_collection(settings.collection_name)
    except Exception:
        # Collection may not exist yet (or API may raise a specific not-found error).
        existing = set()
        for c in client.list_collections():
            existing.add(c.name if hasattr(c, "name") else str(c))
        if settings.collection_name in existing:
            raise

    collection = client.create_collection(
        name=settings.collection_name,
        metadata={"hnsw:space": "cosine"},
    )

    ids = [chunk.get("chunk_id", "") for chunk in chunks]
    documents = [chunk.get("text", "") for chunk in chunks]
    metadatas = [
        {
            "chunk_id": chunk.get("chunk_id", ""),
            "source_url": chunk.get("source_url", ""),
            "title": chunk.get("title", ""),
            "amc": chunk.get("amc", ""),
            "kind": chunk.get("kind", ""),
        }
        for chunk in chunks
    ]
    embeddings = vectors.astype(np.float32).tolist()

    # Upsert in batches to avoid large request payloads.
    batch_size = 256
    for start in range(0, len(ids), batch_size):
        end = start + batch_size
        collection.upsert(
            ids=ids[start:end],
            embeddings=embeddings[start:end],
            documents=documents[start:end],
            metadatas=metadatas[start:end],
        )

    print(f"indexed {len(ids)} chunks into {settings.chroma_path} ({settings.collection_name})")
    return 0
