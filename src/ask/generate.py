"""Ask Groq for a cited answer from the retrieved chunks."""

from __future__ import annotations

import json
import re
from typing import Any

from src.ask.retrieve import RetrievalError, retrieve
from src.config import load_settings

_URL_RE = re.compile(r"https?://[^\s)>\]\"']+")


def _load_last_updated(settings) -> str:
    path = settings.corpus_meta_path
    if not path.is_file():
        return "unknown"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "unknown"
    if isinstance(data, dict):
        value = str(data.get("last_updated") or "").strip()
        if value:
            return value
    return "unknown"


def _build_context(hits: list[dict[str, Any]]) -> str:
    if not hits:
        return "(no chunks retrieved)"
    parts: list[str] = []
    for i, hit in enumerate(hits, start=1):
        parts.append(
            "\n".join(
                [
                    f"[Chunk {i}]",
                    f"source_url: {hit.get('source_url', '')}",
                    f"title: {hit.get('title', '')}",
                    f"text: {hit.get('text', '')}",
                ]
            )
        )
    return "\n\n".join(parts)


def _system_prompt(last_updated: str) -> str:
    return (
        "You are a facts-only mutual fund FAQ assistant.\n"
        "Use only the supplied chunks. Do not use outside knowledge.\n"
        "Rules:\n"
        "- Answer a factual question only from the chunks, in at most 3 sentences.\n"
        "- If the fact is not in the chunks, say it is not in the loaded pages and cite the closest official URL from the chunks. Do not invent a number.\n"
        "- Refuse buy, sell, hold, and 'which is better' questions with a facts-only reply and one educational link. Do not give investment advice.\n"
        "- For returns/performance questions, do not calculate or compare anything; point to the factsheet URL in the context.\n"
        "- Cite exactly one source_url from the hits.\n"
        f"- End with: Last updated from sources: {last_updated}\n"
        "Return plain text only."
    )


def _user_prompt(question: str, context: str) -> str:
    return f"Question:\n{question}\n\nRetrieved chunks:\n{context}"


def _strip_trailing_punct(url: str) -> str:
    return url.rstrip(".,;:!?\"'`)")


def _extract_urls(text: str) -> list[str]:
    return [_strip_trailing_punct(m.group(0)) for m in _URL_RE.finditer(text or "")]


def _postprocess_answer(text: str, *, allowed_urls: set[str], fallback_url: str, last_updated: str) -> tuple[str, str]:
    text = (text or "").strip()
    urls = _extract_urls(text)

    # Choose the single URL to keep: first allowed URL in text, else fallback.
    kept = ""
    for url in urls:
        if url in allowed_urls:
            kept = url
            break
    if not kept:
        kept = fallback_url

    # Drop any other URL and keep exactly one citation.
    if urls:
        # Remove all URLs from text, keeping only the first occurrence of the chosen URL.
        def _repl(match: re.Match[str]) -> str:
            url = _strip_trailing_punct(match.group(0))
            if kept and url == kept and kept not in _repl.seen:  # type: ignore[attr-defined]
                _repl.seen.add(kept)  # type: ignore[attr-defined]
                return kept
            return ""

        _repl.seen = set()  # type: ignore[attr-defined]
        text = _URL_RE.sub(_repl, text)
        # Clean up leftover punctuation/spaces from removed URLs.
        text = re.sub(r"[ \t]+\n", "\n", text)
        text = re.sub(r"\(\s*\)", "", text)
        text = re.sub(r"\s{2,}", " ", text).strip()
        text = re.sub(r"[\s,;:]+(?:and|or)\s*$", "", text, flags=re.IGNORECASE).strip()
        text = re.sub(r"\s+([.,;:])", r"\1", text).strip()
        # Ensure the kept URL is present exactly once.
        if kept and kept not in text:
            text = text.rstrip()
            text = f"{text}\nSource: {kept}" if text else f"Source: {kept}"
        else:
            # Remove duplicate kept URLs beyond the first.
            first = text.find(kept)
            if first != -1:
                before = text[: first + len(kept)]
                after = text[first + len(kept) :].replace(kept, "")
                text = before + after
                text = re.sub(r"\s{2,}", " ", text).strip()
    elif kept:
        # Model returned no URL; append the fallback so every answer has one citation.
        text = text.rstrip()
        text = f"{text}\nSource: {kept}" if text else f"Source: {kept}"

    last_line = f"Last updated from sources: {last_updated}"
    if last_line.lower() not in text.lower():
        text = text.rstrip() + ("\n" if text else "") + last_line
    else:
        # Normalize to ensure the exact required line exists at end (best effort).
        # If present but not at end, append the canonical line.
        if not text.rstrip().lower().endswith(last_line.lower()):
            # Remove existing variant and append canonical.
            text = re.sub(r"Last updated from sources:\s*[^\n]*", "", text, flags=re.IGNORECASE).strip()
            text = text.rstrip() + ("\n" if text else "") + last_line

    return text.strip(), kept


def _call_groq(*, question: str, context: str, settings) -> str:
    if not settings.groq_api_key:
        raise RuntimeError("GROQ_API_KEY is missing. Set it in .env.")
    if not settings.groq_model:
        raise RuntimeError("GROQ_MODEL is missing. Set it in .env.")

    from groq import Groq

    client = Groq(api_key=settings.groq_api_key)
    last_updated = _load_last_updated(settings)
    response = client.chat.completions.create(
        model=settings.groq_model,
        temperature=0,
        messages=[
            {"role": "system", "content": _system_prompt(last_updated)},
            {"role": "user", "content": _user_prompt(question, context)},
        ],
    )
    content = ""
    try:
        content = response.choices[0].message.content or ""
    except Exception:
        content = ""
    return content.strip()


def answer(question: str) -> dict[str, Any]:
    """Answer a question using retrieval + Groq, with post-checks."""
    settings = load_settings()
    last_updated = _load_last_updated(settings)

    try:
        result = retrieve(question)
    except RetrievalError as exc:
        return {
            "question": (question or "").strip(),
            "answer": str(exc),
            "source_url": "",
            "blocked": False,
            "error": True,
        }

    if result.get("blocked"):
        return {
            "question": result.get("question", ""),
            "answer": result.get("message", ""),
            "source_url": "",
            "blocked": True,
            "error": False,
            "hits": [],
        }

    hits = result.get("hits") or []
    context = _build_context(hits)

    try:
        raw = _call_groq(question=result.get("question", question), context=context, settings=settings)
    except Exception as exc:
        # Short error. No uncited answer.
        message = str(exc).strip() or "Groq request failed."
        if "GROQ_API_KEY" in message or "GROQ_MODEL" in message:
            short = message
        else:
            short = f"Could not generate an answer: {message}"
        return {
            "question": result.get("question", question),
            "answer": short,
            "source_url": "",
            "blocked": False,
            "error": True,
            "trace_id": result.get("trace_id"),
            "hits": hits,
        }

    allowed_urls = {str(hit.get("source_url") or "").strip() for hit in hits if hit.get("source_url")}
    refusal_url = (settings.refusal_url or "").strip()
    if refusal_url:
        allowed_urls.add(refusal_url)
    fallback_url = ""
    for hit in hits:
        url = str(hit.get("source_url") or "").strip()
        if url:
            fallback_url = url
            break
    if not fallback_url:
        fallback_url = refusal_url

    final_text, source_url = _postprocess_answer(
        raw,
        allowed_urls=allowed_urls,
        fallback_url=fallback_url,
        last_updated=last_updated,
    )

    # Update trace with answer metadata (best effort).
    trace_path = result.get("trace_path")
    if trace_path:
        try:
            trace = json.loads(open(trace_path, encoding="utf-8").read())
            if isinstance(trace, dict):
                trace["answer"] = final_text
                trace["source_url"] = source_url
                trace["groq_model"] = settings.groq_model
                with open(trace_path, "w", encoding="utf-8") as handle:
                    json.dump(trace, handle, ensure_ascii=False, indent=2)
        except Exception:
            pass

    return {
        "question": result.get("question", question),
        "answer": final_text,
        "source_url": source_url,
        "blocked": False,
        "error": False,
        "trace_id": result.get("trace_id"),
        "hits": hits,
    }
