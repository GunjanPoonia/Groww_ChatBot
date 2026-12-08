"""Load config.yaml and .env into a single settings object."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]

_PATH_KEYS = (
    "chroma_path",
    "sources_path",
    "raw_dir",
    "documents_path",
    "chunks_path",
    "manifest_path",
    "vectors_path",
    "load_log_path",
    "corpus_meta_path",
    "traces_dir",
)


@dataclass(frozen=True)
class Settings:
    embedding_model: str
    chroma_path: Path
    collection_name: str
    top_k: int
    sources_path: Path
    llm_provider: str
    raw_dir: Path
    documents_path: Path
    chunks_path: Path
    manifest_path: Path
    vectors_path: Path
    load_log_path: Path
    corpus_meta_path: Path
    traces_dir: Path
    section_chunk_chars: int
    section_overlap_chars: int
    refusal_url: str
    groq_api_key: str
    groq_model: str


def _resolve(root: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return root / path


def load_settings() -> Settings:
    config_path = ROOT / "config.yaml"
    if not config_path.is_file():
        raise FileNotFoundError(config_path)

    load_dotenv(ROOT / ".env", override=False)
    with config_path.open(encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}

    missing = [key for key in (*_PATH_KEYS, "embedding_model", "collection_name", "top_k", "llm_provider") if key not in raw]
    if missing:
        raise KeyError(f"config.yaml is missing: {', '.join(missing)}")

    paths = {key: _resolve(ROOT, str(raw[key])) for key in _PATH_KEYS}
    return Settings(
        embedding_model=str(raw["embedding_model"]),
        collection_name=str(raw["collection_name"]),
        top_k=int(raw["top_k"]),
        llm_provider=str(raw["llm_provider"]),
        section_chunk_chars=int(raw.get("section_chunk_chars", 500)),
        section_overlap_chars=int(raw.get("section_overlap_chars", 80)),
        refusal_url=str(raw.get("refusal_url", "")),
        groq_api_key=os.environ.get("GROQ_API_KEY", ""),
        groq_model=os.environ.get("GROQ_MODEL", ""),
        **paths,
    )
