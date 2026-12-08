from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

# Ensure repo root is importable on Vercel.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from src.ask.generate import answer

app = FastAPI(title="Groww MF FAQ Assistant")

EXAMPLES = [
    "What is the expense ratio of HDFC Equity Fund Direct Growth?",
    "What is the exit load of SBI Large Cap Direct Plan Growth?",
    "How do I download a capital-gains statement?",
]


class AskRequest(BaseModel):
    question: str = ""


from pathlib import Path as _Path

_UI_HTML_PATH = _Path(__file__).resolve().parents[1] / "src" / "ui" / "web.html"
_FALLBACK_HTML = """<!doctype html><html><body><h1>Mutual Fund FAQ Assistant</h1><p>UI file missing.</p></body></html>"""


def _load_index_html() -> str:
    try:
        return _UI_HTML_PATH.read_text(encoding="utf-8")
    except OSError:
        return _FALLBACK_HTML


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse(_load_index_html())


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/status")
def status() -> dict[str, Any]:
    import os
    from src.config import load_settings

    settings = load_settings()
    return {
        "status": "ok",
        "groq_api_key_set": bool((os.environ.get("GROQ_API_KEY") or settings.groq_api_key or "").strip()),
        "groq_model": (os.environ.get("GROQ_MODEL") or settings.groq_model or "").strip(),
        "chunks_exists": settings.chunks_path.exists(),
        "vercel": bool(os.environ.get("VERCEL")),
    }


@app.post("/api/ask")
def ask(req: AskRequest) -> JSONResponse:
    question = (req.question or "").strip()
    if not question:
        return JSONResponse({"question": "", "answer": "Enter a question first.", "source_url": "", "error": True})
    try:
        result: dict[str, Any] = answer(question)
    except Exception as exc:
        result = {
            "question": question,
            "answer": f"Something went wrong while answering: {exc}",
            "source_url": "",
            "error": True,
        }
    return JSONResponse(
        {
            "question": result.get("question", question),
            "answer": result.get("answer", ""),
            "source_url": result.get("source_url", ""),
            "blocked": bool(result.get("blocked", False)),
            "error": bool(result.get("error", False)),
        }
    )
