"""Fetch the source-list URLs and store each response. Do not follow page links."""

from __future__ import annotations

import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

from src.config import load_settings

_COLUMNS = ("url", "amc", "title", "page_type")
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def slug_for(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.strip("/")
    if parsed.query:
        path = f"{path}__{parsed.query}" if path else parsed.query
    slug = path.replace("/", "__")
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", slug).strip("._")
    return slug or "index"


def read_sources(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = set(reader.fieldnames or [])
        missing = [name for name in _COLUMNS if name not in fields]
        if missing:
            raise ValueError(f"sources.csv is missing columns: {', '.join(missing)}")
        rows: list[dict[str, str]] = []
        for row in reader:
            url = (row.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                raise ValueError(f"source url must be http or https: {url}")
            rows.append({name: (row.get(name) or "").strip() for name in _COLUMNS})
    if not rows:
        raise ValueError("sources.csv has no urls")
    return rows


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def scrape() -> int:
    settings = load_settings()
    rows = read_sources(settings.sources_path)
    settings.raw_dir.mkdir(parents=True, exist_ok=True)

    ok: list[str] = []
    failed: list[dict[str, object]] = []
    headers = {"User-Agent": _USER_AGENT, "Accept": "text/html"}

    with httpx.Client(timeout=30.0, follow_redirects=True, headers=headers) as client:
        for row in rows:
            url = row["url"]
            try:
                response = client.get(url)
            except httpx.HTTPError as exc:
                failed.append({"url": url, "http_status": None, "error": str(exc)})
                print(f"fail {url}")
                continue
            if response.status_code != 200:
                failed.append(
                    {"url": url, "http_status": response.status_code, "error": "http status"}
                )
                print(f"fail {response.status_code} {url}")
                continue
            document = {
                "url": url,
                "amc": row["amc"],
                "page_type": row["page_type"],
                "html": response.text,
                "http_status": response.status_code,
                "fetched_at": _now(),
            }
            target = settings.raw_dir / f"{slug_for(url)}.json"
            target.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
            ok.append(url)
            print(f"ok {url}")

    log = {"ran_at": _now(), "ok": ok, "failed": failed}
    settings.load_log_path.parent.mkdir(parents=True, exist_ok=True)
    settings.load_log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"scraped {len(ok)} ok, {len(failed)} failed")
    return 0 if ok else 1
