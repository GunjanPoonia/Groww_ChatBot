"""Turn raw HTML files into one document per page."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from src.config import load_settings


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _read_log(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _write_log(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _normalize_text(text: str) -> str:
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        if line:
            lines.append(line)
    return "\n".join(lines)


def _extract_embedded_json(soup: BeautifulSoup) -> list[str]:
    blocks: list[str] = []

    next_data = soup.find("script", id="__NEXT_DATA__")
    if next_data:
        content = next_data.string or next_data.get_text()
        content = content.strip() if content else ""
        if content:
            blocks.append(content)

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        content = script.string or script.get_text()
        content = content.strip() if content else ""
        if content:
            blocks.append(content)

    return blocks


def _extract_title(soup: BeautifulSoup, csv_title: str) -> str:
    h1 = soup.find("h1")
    if h1:
        text = " ".join(h1.get_text(" ", strip=True).split())
        if text:
            return text
    title_tag = soup.find("title")
    if title_tag:
        text = " ".join(title_tag.get_text(" ", strip=True).split())
        if text:
            return text
    return csv_title.strip()


def _document_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    visible = BeautifulSoup(html, "html.parser")
    for tag in visible(["script", "style", "noscript"]):
        tag.decompose()
    body = visible.body or visible
    text = _normalize_text(body.get_text("\n", strip=True))

    embedded = _extract_embedded_json(soup)
    if embedded:
        parts = [text] if text else []
        parts.append("Embedded data")
        parts.extend(embedded)
        text = "\n".join(part for part in parts if part)
    return text.strip()


def _csv_titles(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        titles: dict[str, str] = {}
        for row in reader:
            url = (row.get("url") or "").strip()
            if url:
                titles[url] = (row.get("title") or "").strip()
        return titles


def load_documents() -> int:
    settings = load_settings()
    raw_dir = settings.raw_dir
    if not raw_dir.is_dir():
        print(f"No raw directory: {raw_dir}")
        return 1

    raw_files = sorted(raw_dir.glob("*.json"))
    if not raw_files:
        print(f"No raw files in {raw_dir}")
        return 1

    titles_by_url = _csv_titles(settings.sources_path)
    documents: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []

    for path in raw_files:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            skipped.append({"file": path.name, "url": "", "reason": f"invalid raw json: {exc}"})
            print(f"skip {path.name}")
            continue

        url = str(raw.get("url") or "").strip()
        amc = str(raw.get("amc") or "").strip()
        page_type = str(raw.get("page_type") or "").strip()
        html = raw.get("html")
        if not isinstance(html, str) or not html.strip():
            skipped.append({"file": path.name, "url": url, "reason": "missing html"})
            print(f"skip {path.name}")
            continue

        soup = BeautifulSoup(html, "html.parser")
        csv_title = titles_by_url.get(url, str(raw.get("title") or ""))
        title = _extract_title(soup, csv_title=csv_title)
        text = _document_text(html)
        if not text:
            skipped.append({"file": path.name, "url": url, "reason": "empty extracted text"})
            print(f"skip {path.name}")
            continue

        documents.append(
            {
                "url": url,
                "amc": amc,
                "page_type": page_type,
                "title": title,
                "text": text,
            }
        )
        print(f"ok {url or path.name}")

    settings.documents_path.parent.mkdir(parents=True, exist_ok=True)
    with settings.documents_path.open("w", encoding="utf-8") as handle:
        for doc in documents:
            handle.write(json.dumps(doc, ensure_ascii=False) + "\n")

    log = _read_log(settings.load_log_path)
    log["load_ran_at"] = _now_utc()
    log["load_ok"] = [doc["url"] for doc in documents]
    log["load_skipped"] = skipped
    _write_log(settings.load_log_path, log)

    meta = {
        "last_updated": _today_utc(),
        "document_count": len(documents),
        "source": "load",
    }
    settings.corpus_meta_path.parent.mkdir(parents=True, exist_ok=True)
    settings.corpus_meta_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"loaded {len(documents)} documents, skipped {len(skipped)}")
    return 0 if documents else 1
