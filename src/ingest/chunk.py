"""Chunk documents into fact and section records."""

from __future__ import annotations

import json
import re
from typing import Any

from src.config import load_settings
from src.ingest.scrape import slug_for

_FACT_FIELDS: list[tuple[str, tuple[str, ...]]] = [
    ("Expense ratio", ("expense ratio", "total expense ratio", "ter")),
    ("Exit load", ("exit load",)),
    ("Minimum SIP", ("minimum sip amount", "minimum sip", "min sip", "sip amount")),
    ("Lock-in", ("lock-in period", "lock in period", "lock-in", "lock in", "lockin")),
    ("Riskometer", ("riskometer", "risk level", "risk")),
    ("Benchmark", ("benchmark index", "benchmark")),
    ("Minimum lump sum", ("minimum lump sum", "min lump sum", "minimum investment", "min investment")),
    ("Fund category", ("fund category", "scheme category", "category")),
]

# Build label patterns. Require the alias to be a full label (not a prefix of a longer word).
_LABEL_PATTERNS: list[tuple[str, re.Pattern[str]]] = []
for _canonical, _aliases in _FACT_FIELDS:
    for _alias in sorted(_aliases, key=len, reverse=True):
        _LABEL_PATTERNS.append(
            (
                _canonical,
                re.compile(
                    r"^\s*" + re.escape(_alias) + r"(?![A-Za-z0-9])\s*[:\-]?\s*(.*)$",
                    re.IGNORECASE,
                ),
            )
        )


def _normalize_lines(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.splitlines():
        line = " ".join(raw.split()).strip()
        if line:
            lines.append(line)
    return lines


def _is_label_line(line: str) -> str | None:
    for canonical, pattern in _LABEL_PATTERNS:
        m = pattern.match(line)
        if not m:
            continue
        rest = " ".join(m.group(1).split()).strip()
        # Treat as a label line (even if value on next line) when it looks like a label.
        if rest == "" or _looks_like_value(rest, canonical):
            return canonical
        # Also treat as label if the line is basically "<label>: <something>"
        # (pattern already matched at start).
        return canonical
    return None


def _looks_like_value(value: str, canonical: str) -> bool:
    if not value:
        return False
    # Reject values that are clearly prose sentences.
    if len(value) > 140:
        return False
    # Reject common non-value continuations for "risk" / "category" etc.
    lower = value.lower()
    bad_starts = (
        "factors",
        "factor",
        "involved",
        "associated",
        "of ",
        "is ",
        "are ",
        "may ",
        "will ",
        "can ",
        "should ",
        "that ",
        "which ",
    )
    if any(lower.startswith(b) for b in bad_starts):
        return False
    # A value usually contains a number, percent, currency, date, a known risk word, or is short.
    if re.search(r"[0-9%₹]|rs\.?\b|nil|none|n/?a|not applicable", lower):
        return True
    risk_words = {
        "low", "moderate", "moderately low", "moderately high", "high", "very high",
        "low to moderate", "moderate to high",
    }
    if lower in risk_words:
        return True
    # Short category/benchmark-like values are okay.
    if canonical in {"Fund category", "Benchmark", "Lock-in"} and len(value) <= 80:
        # but avoid sentence-like values
        if value.endswith("."):
            return False
        if len(value.split()) <= 12:
            return True
    # Generic short value
    if len(value) <= 60 and not value.endswith("."):
        return True
    return False


def _extract_fact_from_line(line: str) -> tuple[str, str] | None:
    for canonical, pattern in _LABEL_PATTERNS:
        m = pattern.match(line)
        if not m:
            continue
        rest = " ".join(m.group(1).split()).strip()
        if rest in {"", ":", "-", "—"}:
            return (canonical, "")
        if not _looks_like_value(rest, canonical):
            # Matched the label but remainder is prose/noise (e.g. "Risk factors...").
            return None
        return (canonical, rest)
    return None


def _looks_like_heading(line: str) -> bool:
    if len(line) > 90:
        return False
    if line.endswith((".", "!", "?")):
        return False
    words = line.split()
    if not words or len(words) > 12:
        return False
    if re.match(r"^[A-Za-z0-9][A-Za-z0-9 &()/,'\-]*$", line):
        if line.isupper():
            return True
        alpha = [w for w in words if re.search(r"[A-Za-z]", w)]
        if alpha:
            capitalized = sum(1 for w in alpha if w[0].isupper())
            if capitalized >= max(1, len(alpha) - 1):
                return True
    return False


def _split_visible_and_embedded(text: str) -> tuple[str, str]:
    marker = "\nEmbedded data\n"
    if marker in text:
        before, after = text.split(marker, 1)
        return before.strip(), after.strip()
    if text.strip() == "Embedded data":
        return "", ""
    if text.startswith("Embedded data\n"):
        return "", text[len("Embedded data\n") :].strip()
    return text.strip(), ""


def _extract_facts_from_embedded_json(embedded: str, seen: set[str]) -> list[tuple[str, str]]:
    """Best-effort fact extraction from embedded JSON blobs."""
    facts: list[tuple[str, str]] = []
    if not embedded:
        return facts

    candidates: list[Any] = []
    for block in re.split(r"(?<=\})\s*(?=\{)|(?<=\])\s*(?=\[)", embedded):
        block = block.strip()
        if not block:
            continue
        try:
            candidates.append(json.loads(block))
        except json.JSONDecodeError:
            # try line by line
            for line in block.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    candidates.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    key_map: dict[str, str] = {}
    for canonical, aliases in _FACT_FIELDS:
        for alias in aliases:
            key_map[alias.lower()] = canonical
            key_map[alias.lower().replace(" ", "_")] = canonical
            key_map[alias.lower().replace(" ", "")] = canonical
            key_map[alias.lower().replace("-", "_")] = canonical
    key_map.update(
        {
            "expense_ratio": "Expense ratio",
            "expenseratio": "Expense ratio",
            "ter": "Expense ratio",
            "exit_load": "Exit load",
            "exitload": "Exit load",
            "min_sip": "Minimum SIP",
            "minsip": "Minimum SIP",
            "minimum_sip_amount": "Minimum SIP",
            "sip_min_amount": "Minimum SIP",
            "minimum_sip_installment": "Minimum SIP",
            "lock_in": "Lock-in",
            "lockinperiod": "Lock-in",
            "lock_in_period": "Lock-in",
            "riskometer": "Riskometer",
            "risk": "Riskometer",
            "risk_level": "Riskometer",
            "scheme_riskometer": "Riskometer",
            "benchmark": "Benchmark",
            "benchmark_name": "Benchmark",
            "benchmark_index": "Benchmark",
            "min_investment": "Minimum lump sum",
            "minimum_investment": "Minimum lump sum",
            "min_lumpsum": "Minimum lump sum",
            "min_additional_investment": "Minimum lump sum",
            "category": "Fund category",
            "fund_category": "Fund category",
            "scheme_category": "Fund category",
            "sub_category": "Fund category",
        }
    )

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if not isinstance(k, str):
                    walk(v)
                    continue
                norm = k.lower().strip().replace(" ", "_").replace("-", "_")
                canonical = key_map.get(norm) or key_map.get(k.lower().strip())
                if canonical and canonical not in seen:
                    value = None
                    if isinstance(v, (str, int, float)) and str(v).strip():
                        value = str(v).strip()
                    elif isinstance(v, dict):
                        for vk in ("value", "name", "label", "display_value", "text", "min_amount"):
                            vv = v.get(vk)
                            if isinstance(vv, (str, int, float)) and str(vv).strip():
                                value = str(vv).strip()
                                break
                    if value and _looks_like_value(value, canonical):
                        facts.append((canonical, value))
                        seen.add(canonical)
                walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    for obj in candidates:
        walk(obj)
    return facts


def _find_mf_server_data(embedded: str) -> dict[str, Any] | None:
    """Return ``props.pageProps.mfServerSideData`` from embedded page JSON, if present."""
    if not embedded:
        return None
    decoder = json.JSONDecoder()
    index = 0
    length = len(embedded)
    while index < length:
        while index < length and embedded[index] not in "{[":
            index += 1
        if index >= length:
            break
        try:
            obj, end = decoder.raw_decode(embedded, index)
        except json.JSONDecodeError:
            index += 1
            continue
        index = max(end, index + 1)
        if not isinstance(obj, dict):
            continue
        page_props = (obj.get("props") or {}).get("pageProps") or {}
        data = page_props.get("mfServerSideData") if isinstance(page_props, dict) else None
        if isinstance(data, dict):
            return data
    return None


def _clean_scalar(value: Any) -> str:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return " ".join(str(value).split()).strip()


def _format_lock_in(value: Any) -> str:
    if isinstance(value, dict):
        parts = []
        for unit in ("years", "months", "days"):
            amount = value.get(unit)
            if isinstance(amount, (int, float)) and amount:
                parts.append(f"{int(amount)} {unit}")
        return " ".join(parts)
    return _clean_scalar(value)


def _extract_facts_from_mf_data(embedded: str) -> list[tuple[str, str]]:
    """Pull the clean fund fields that Groww ships in mfServerSideData."""
    data = _find_mf_server_data(embedded)
    if not data:
        return []

    facts: list[tuple[str, str]] = []

    def add(label: str, value: Any) -> None:
        text = _clean_scalar(value)
        if not text or text.lower() in {"none", "null", "n/a", "na", "-", "--"}:
            return
        facts.append((label, text))

    expense_ratio = _clean_scalar(data.get("expense_ratio"))
    if expense_ratio:
        add("Expense ratio", expense_ratio if "%" in expense_ratio else f"{expense_ratio}%")

    add("Exit load", data.get("exit_load"))

    min_sip = _clean_scalar(data.get("min_sip_investment"))
    if min_sip:
        add("Minimum SIP", min_sip if "₹" in min_sip else f"₹{min_sip}")

    min_lumpsum = _clean_scalar(data.get("min_investment_amount"))
    if min_lumpsum:
        add("Minimum lump sum", min_lumpsum if "₹" in min_lumpsum else f"₹{min_lumpsum}")

    lock_in = _format_lock_in(data.get("lock_in"))
    if lock_in and lock_in not in {"0", "0 days"}:
        add("Lock-in", lock_in)

    return_stats = data.get("return_stats")
    if isinstance(return_stats, list) and return_stats and isinstance(return_stats[0], dict):
        add("Riskometer", return_stats[0].get("risk"))

    add("Benchmark", data.get("benchmark_name") or data.get("benchmark"))

    category = _clean_scalar(data.get("category"))
    sub_category = _clean_scalar(data.get("sub_category"))
    if category and sub_category:
        add("Fund category", f"{category} - {sub_category}")
    elif category:
        add("Fund category", category)

    return facts


def _extract_facts(visible_text: str, embedded_text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Return (facts, remaining_visible_lines)."""
    lines = _normalize_lines(visible_text)
    facts: list[tuple[str, str]] = _extract_facts_from_mf_data(embedded_text)
    seen: set[str] = {label for label, _ in facts}
    consumed: set[int] = set()

    i = 0
    while i < len(lines):
        line = lines[i]
        extracted = _extract_fact_from_line(line)
        if extracted is None:
            # Maybe it's a label-only line (value on next line)
            label = _is_label_line(line)
            if label and label not in seen:
                # check if line was "Label:" with no value
                mval = None
                for canonical, pattern in _LABEL_PATTERNS:
                    if canonical != label:
                        continue
                    m = pattern.match(line)
                    if m:
                        mval = " ".join(m.group(1).split()).strip()
                        break
                if not mval and i + 1 < len(lines):
                    nxt = lines[i + 1]
                    if _is_label_line(nxt) is None and _looks_like_value(nxt, label):
                        facts.append((label, nxt))
                        seen.add(label)
                        consumed.add(i)
                        consumed.add(i + 1)
                        i += 2
                        continue
            i += 1
            continue
        canonical, value = extracted
        if not value:
            if i + 1 < len(lines):
                nxt = lines[i + 1]
                if _is_label_line(nxt) is None and _looks_like_value(nxt, canonical):
                    value = nxt
                    consumed.add(i + 1)
                    i += 1
        if value and canonical not in seen:
            facts.append((canonical, value))
            seen.add(canonical)
            consumed.add(i)
        elif value:
            consumed.add(i)
        i += 1

    # Fallback: mine embedded JSON for missing fact fields.
    for canonical, value in _extract_facts_from_embedded_json(embedded_text, seen):
        facts.append((canonical, value))
        seen.add(canonical)

    remaining = [line for idx, line in enumerate(lines) if idx not in consumed]
    return facts, remaining


def _split_long_text(text: str, target_chars: int, overlap_chars: int) -> list[str]:
    """Split a long section into overlapping windows of about target_chars."""
    pieces: list[str] = []
    length = len(text)
    start = 0
    while start < length:
        end = min(length, start + target_chars)
        if end < length:
            window = text[start:end]
            split_at = max(window.rfind("\n"), window.rfind(" "))
            if split_at > target_chars // 2:
                end = start + split_at
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= length:
            break
        start = max(end - overlap_chars, start + 1)
    return pieces


def _pack_sections(lines: list[str], target_chars: int, overlap_chars: int) -> list[str]:
    """Pack prose into chunks of about target_chars, using headings as soft breaks."""
    if not lines:
        return []

    sections: list[str] = []
    current: list[str] = []
    for line in lines:
        if _looks_like_heading(line) and current:
            sections.append("\n".join(current).strip())
            current = [line]
        else:
            current.append(line)
    if current:
        sections.append("\n".join(current).strip())

    chunks: list[str] = []
    buffer = ""
    for section in sections:
        if not section:
            continue
        if len(section) > target_chars:
            # Flush the current buffer before handling a long section.
            if buffer:
                chunks.append(buffer.strip())
                buffer = ""
            chunks.extend(_split_long_text(section, target_chars, overlap_chars))
            continue

        candidate = f"{buffer}\n{section}".strip() if buffer else section
        if len(candidate) <= target_chars:
            buffer = candidate
        else:
            if buffer:
                chunks.append(buffer.strip())
            buffer = section

    if buffer:
        chunks.append(buffer.strip())
    return chunks


def _slug_name(url: str) -> str:
    """Human-readable name derived from URL slug, used as a retrieval alias."""
    from urllib.parse import urlparse

    path = urlparse(url).path.strip("/")
    slug = path.rsplit("/", 1)[-1] if path else ""
    slug = slug.replace("-", " ").replace("_", " ").strip()
    return " ".join(slug.split())


def _make_fact_chunk(doc: dict[str, str], label: str, value: str) -> str:
    scheme = doc.get("title") or ""
    amc = doc.get("amc") or ""
    url = doc.get("url") or ""
    parts = []
    if scheme:
        parts.append(f"Scheme: {scheme}")
    if amc:
        parts.append(f"AMC: {amc}")
    parts.append(f"Fact: {label}")
    parts.append(f"Value: {value}")
    alias = _slug_name(url)
    # Include URL slug as alias when it differs from scheme name (e.g. Groww slug
    # uses "hdfc-equity-fund..." for "HDFC Flexi Cap...").
    if alias and scheme and alias.lower() not in scheme.lower() and scheme.lower() not in alias.lower():
        parts.append(f"Page: {alias}")
    return "\n".join(parts)


def _boilerplate_lines(documents: list[dict[str, str]], min_docs: int) -> set[str]:
    """Find site-wide lines (nav/footer) that repeat across many documents."""
    doc_freq: dict[str, int] = {}
    for doc in documents:
        visible, _ = _split_visible_and_embedded(doc.get("text", ""))
        seen: set[str] = set()
        for line in _normalize_lines(visible):
            key = line.lower()
            if key not in seen:
                seen.add(key)
                doc_freq[key] = doc_freq.get(key, 0) + 1
    return {line for line, count in doc_freq.items() if count >= min_docs}


def chunk_documents() -> int:
    settings = load_settings()
    docs_path = settings.documents_path
    if not docs_path.is_file():
        print(f"No documents file: {docs_path}")
        return 1

    documents: list[dict[str, str]] = []
    with docs_path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                documents.append({k: str(v) if v is not None else "" for k, v in obj.items()})

    if not documents:
        print(f"No documents in {docs_path}")
        return 1

    # Lines repeated across many pages are site nav/footer, not page prose.
    boilerplate = _boilerplate_lines(documents, min_docs=max(3, len(documents) // 4))

    chunks: list[dict[str, str]] = []
    for doc in documents:
        url = doc.get("url", "").strip()
        title = doc.get("title", "").strip()
        amc = doc.get("amc", "").strip()
        text = doc.get("text", "")
        stem = slug_for(url) if url else "document"
        n = 0

        visible, embedded = _split_visible_and_embedded(text)
        if doc.get("page_type") == "scheme":
            facts, remaining = _extract_facts(visible, embedded)
        else:
            # Fact fields only exist on scheme pages; AMC/education pages are prose.
            facts, remaining = [], _normalize_lines(visible)
        remaining = [line for line in remaining if line.lower() not in boilerplate]

        for label, value in facts:
            chunks.append(
                {
                    "chunk_id": f"{stem}-{n}",
                    "source_url": url,
                    "title": title,
                    "amc": amc,
                    "kind": "fact",
                    "text": _make_fact_chunk(doc, label, value),
                }
            )
            n += 1

        section_chunks = _pack_sections(
            remaining,
            target_chars=settings.section_chunk_chars,
            overlap_chars=settings.section_overlap_chars,
        )
        if doc.get("page_type") == "education":
            # Service pages carry a lot of nav/footer chrome. Keep prose blocks
            # (which end sentences) and anything that names the requested topic.
            section_chunks = [
                chunk
                for chunk in section_chunks
                if "." in chunk or "capital gain" in chunk.lower()
            ]
        # A page that is only site chrome (e.g. a client-rendered help article)
        # leaves almost nothing after boilerplate removal; don't index the crumbs.
        if sum(len(text) for text in section_chunks) < 80:
            section_chunks = []
        for section_text in section_chunks:
            body = section_text
            if title and title.lower() not in section_text.lower()[:120]:
                body = f"{title}\n{section_text}"
            chunks.append(
                {
                    "chunk_id": f"{stem}-{n}",
                    "source_url": url,
                    "title": title,
                    "amc": amc,
                    "kind": "section",
                    "text": body,
                }
            )
            n += 1

        if n == 0:
            fallback = "\n".join(remaining).strip() or text.strip()
            if len(fallback) < 80:
                continue
            if len(fallback) > settings.section_chunk_chars:
                fallback = fallback[: settings.section_chunk_chars].strip()
            chunks.append(
                {
                    "chunk_id": f"{stem}-{n}",
                    "source_url": url,
                    "title": title,
                    "amc": amc,
                    "kind": "section",
                    "text": fallback,
                }
            )

    settings.chunks_path.parent.mkdir(parents=True, exist_ok=True)
    with settings.chunks_path.open("w", encoding="utf-8") as handle:
        for chunk in chunks:
            handle.write(json.dumps(chunk, ensure_ascii=False) + "\n")

    fact_count = sum(1 for c in chunks if c["kind"] == "fact")
    section_count = sum(1 for c in chunks if c["kind"] == "section")
    print(f"chunked {len(documents)} documents into {len(chunks)} chunks ({fact_count} fact, {section_count} section)")
    return 0 if chunks else 1
